package dashboard

import (
	"encoding/json"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

const dailyResearchReviewEventType = "paper.daily_research_review.recorded"

func decodedDailyReview(event runtimeEvent) (*opsruntime.DailyResearchReview, bool) {
	if event.eventType != dailyResearchReviewEventType || event.createdAt.IsZero() {
		return nil, false
	}
	var payload struct {
		Review opsruntime.DailyResearchReview `json:"review"`
	}
	if json.Unmarshal([]byte(event.payload), &payload) != nil || payload.Review.SchemaVersion != 2 || !validDate(payload.Review.TradingDate) || payload.Review.ReviewID == "" || payload.Review.Revision < 1 || len(payload.Review.Subjects) < 2 {
		return nil, false
	}
	return &payload.Review, true
}

func dailyReviewForDate(events []runtimeEvent, day string) *opsruntime.DailyResearchReview {
	var latest *opsruntime.DailyResearchReview
	var sequence int64
	for _, event := range events {
		review, ok := decodedDailyReview(event)
		if ok && review.TradingDate == day && (latest == nil || event.sequence > sequence) {
			latest, sequence = review, event.sequence
		}
	}
	return latest
}

func latestDailyReview(events []runtimeEvent) *opsruntime.DailyResearchReview {
	var latest *opsruntime.DailyResearchReview
	var sequence int64
	for _, event := range events {
		review, ok := decodedDailyReview(event)
		if ok && (latest == nil || review.TradingDate > latest.TradingDate || review.TradingDate == latest.TradingDate && event.sequence > sequence) {
			latest, sequence = review, event.sequence
		}
	}
	return latest
}
