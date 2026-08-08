// Package orchestration 提供父子 Thread 編排的確定性驗證契約。
package orchestration

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// Resolver 是檔案系統 seam。它只解析已存在的路徑；不存在以 exists=false 回傳，無法確定則回傳 error。
type Resolver interface {
	ResolveExisting(path string) (resolved string, exists bool, err error)
}

// OSResolver 是正式filesystem adapter，以Lstat與EvalSymlinks解析既有檔案或junction。
type OSResolver struct{}

func (OSResolver) ResolveExisting(path string) (string, bool, error) {
	if _, err := os.Lstat(path); err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return "", false, nil
		}
		return "", false, err
	}

	resolved := path
	if target, err := os.Readlink(path); err == nil {
		if !filepath.IsAbs(target) {
			target = filepath.Join(filepath.Dir(path), target)
		}
		resolved = target
	}
	resolved, err := filepath.EvalSymlinks(resolved)
	if err != nil {
		return "", false, err
	}
	abs, err := filepath.Abs(resolved)
	if err != nil {
		return "", false, err
	}
	return abs, true, nil
}

// DetectWriteSetConflicts 回報兩個write set在canonical component層級是否重疊。
// 路徑無法確定時回傳error，呼叫端必須阻擋fan-out。
func DetectWriteSetConflicts(repositoryRoot string, left, right []string, resolver Resolver) (bool, error) {
	for _, leftPath := range left {
		canonicalLeft, err := CanonicalRepositoryPath(repositoryRoot, leftPath, resolver)
		if err != nil {
			return false, err
		}
		for _, rightPath := range right {
			canonicalRight, err := CanonicalRepositoryPath(repositoryRoot, rightPath, resolver)
			if err != nil {
				return false, err
			}
			if canonicalLeft == canonicalRight || strings.HasPrefix(canonicalLeft, canonicalRight+"/") || strings.HasPrefix(canonicalRight, canonicalLeft+"/") {
				return true, nil
			}
		}
	}
	return false, nil
}

// CanonicalRepositoryPath 將Windows風格的Repository相對路徑轉成小寫、/分隔的實體component路徑。
// 任一絕對路徑、Repository escape或實體解析不確定都會fail closed。
// Parent Report raw paths must already equal this output so strict report and fan-in use one canonical contract.
func CanonicalRepositoryPath(repositoryRoot, rawPath string, resolver Resolver) (string, error) {
	if resolver == nil {
		return "", errors.New("缺少檔案系統Resolver")
	}
	if strings.TrimSpace(repositoryRoot) == "" || strings.TrimSpace(rawPath) == "" {
		return "", errors.New("Repository根目錄與路徑不得為空")
	}
	if isAbsoluteWindowsPath(rawPath) {
		return "", errors.New("write set路徑必須是Repository相對路徑")
	}

	components, err := relativeComponents(rawPath)
	if err != nil {
		return "", err
	}
	root, exists, err := resolver.ResolveExisting(repositoryRoot)
	if err != nil || !exists {
		return "", errors.New("Repository實體根目錄無法確定")
	}
	root = normalizedPhysical(root)
	if root == "" || isAbsoluteWindowsPath(root) == false {
		return "", errors.New("Repository實體根目錄無效")
	}

	current := root
	for index, component := range components {
		candidate := joinWindowsPath(current, component)
		resolved, exists, resolveErr := resolver.ResolveExisting(candidate)
		if resolveErr != nil {
			return "", fmt.Errorf("最近既有祖先無法確定：%w", resolveErr)
		}
		if exists {
			current = normalizedPhysical(resolved)
			if !isWithinWindowsPath(root, current) {
				return "", errors.New("symlink或junction離開Repository")
			}
			continue
		}

		for _, unresolved := range components[index:] {
			current = joinWindowsPath(current, unresolved)
		}
		break
	}
	if !isWithinWindowsPath(root, current) {
		return "", errors.New("路徑離開Repository")
	}
	canonical, err := repositoryRelativePhysicalPath(root, current)
	if err != nil {
		return "", err
	}
	if canonical == "" {
		return "", errors.New("write set不得指向Repository根目錄")
	}
	return strings.ToLower(canonical), nil
}

func relativeComponents(rawPath string) ([]string, error) {
	parts := strings.FieldsFunc(rawPath, func(value rune) bool { return value == '/' || value == '\\' })
	components := make([]string, 0, len(parts))
	for _, part := range parts {
		switch part {
		case "", ".":
			continue
		case "..":
			if len(components) == 0 {
				return nil, errors.New("路徑離開Repository")
			}
			components = components[:len(components)-1]
		default:
			if strings.Contains(part, ":") {
				return nil, errors.New("Repository相對路徑不得包含ADS colon")
			}
			components = append(components, part)
		}
	}
	if len(components) == 0 {
		return nil, errors.New("write set路徑不得為空或Repository根目錄")
	}
	return components, nil
}

func repositoryRelativePhysicalPath(root, candidate string) (string, error) {
	root = normalizedPhysical(root)
	candidate = normalizedPhysical(candidate)
	if !isWithinWindowsPath(root, candidate) {
		return "", errors.New("路徑離開Repository")
	}
	if len(candidate) < len(root) {
		return "", errors.New("Repository相對路徑無效")
	}
	relative := strings.Trim(candidate[len(root):], "/")
	if relative == "" {
		return "", errors.New("write set不得指向Repository根目錄")
	}
	return relative, nil
}

func isAbsoluteWindowsPath(value string) bool {
	value = strings.TrimSpace(value)
	if value == "" {
		return true
	}
	if strings.HasPrefix(value, `\\`) || strings.HasPrefix(value, `//`) || strings.HasPrefix(value, `\`) || strings.HasPrefix(value, "/") {
		return true
	}
	return len(value) >= 2 && value[1] == ':'
}

func normalizedPhysical(value string) string {
	value = strings.ReplaceAll(strings.TrimSpace(value), `\`, "/")
	return strings.TrimRight(value, "/")
}

func joinWindowsPath(base, component string) string {
	return strings.TrimRight(normalizedPhysical(base), "/") + "/" + component
}

func isWithinWindowsPath(root, candidate string) bool {
	root = strings.ToLower(normalizedPhysical(root))
	candidate = strings.ToLower(normalizedPhysical(candidate))
	return candidate == root || strings.HasPrefix(candidate, root+"/")
}
