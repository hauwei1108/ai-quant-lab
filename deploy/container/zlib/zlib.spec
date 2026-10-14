%global debug_package %{nil}
%global _build_id_links none

Name:           zlib
Version:        1.3.2
Release:        2.aiql.cve202685091%{?dist}
Summary:        Compression library with the upstream CVE-2026-85091 fix
License:        Zlib
URL:            https://zlib.net/
Source0:        https://zlib.net/fossils/zlib-1.3.2.tar.gz
Patch0:         zlib-1.3.2-cve-2026-85091.patch
BuildRequires:  gcc
BuildRequires:  make
Requires:       glibc

%description
Official zlib 1.3.2 with upstream commit
df84af25dc1942490e1d1c899a07619152a46148 applied. This package preserves
the libz.so.1 ABI used by the Runtime and records the downstream fix in RPM
metadata.

%prep
%autosetup -n zlib-1.3.2 -p1

%build
export CFLAGS="%{optflags} -fPIC"
./configure --prefix=/usr --libdir=%{_libdir}
%make_build

%install
%make_install
rm -f %{buildroot}%{_libdir}/libz.a %{buildroot}%{_libdir}/libz.so
rm -rf %{buildroot}%{_libdir}/pkgconfig
rm -rf %{buildroot}/usr/include %{buildroot}/usr/share

%check
make test

%post -p /sbin/ldconfig
%postun -p /sbin/ldconfig

%files
%license LICENSE
%{_libdir}/libz.so.1
%{_libdir}/libz.so.1.3.2

%changelog
* Wed Oct 14 2026 AI Quant Lab <owner@invalid> - 1.3.2-2.aiql.cve202685091
- Apply upstream CVE-2026-85091 failed-writer state reset.
