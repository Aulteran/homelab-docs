package notify

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"
)

type webhook struct {
	base
	url, token string
}

// NewWebhook returns a notifier that POSTs a JSON event to url, with an
// optional Bearer token. c may be nil.
func NewWebhook(url, token string, c *http.Client) Notifier {
	return &webhook{base: newBase(c), url: url, token: token}
}

func (w *webhook) Name() string { return "webhook" }

type webhookPayload struct {
	Event         string `json:"event"`
	Prayer        string `json:"prayer"`
	Time          string `json:"time"`
	MinutesBefore int    `json:"minutes_before"`
	Location      string `json:"location"`
	Hijri         string `json:"hijri"`
}

func (w *webhook) Send(ctx context.Context, m Message) error {
	payload, err := json.Marshal(webhookPayload{
		Event:         "prayer",
		Prayer:        m.Prayer.String(),
		Time:          m.Time.Format(time.RFC3339),
		MinutesBefore: m.MinutesBefore,
		Location:      m.Location,
		Hijri:         m.Hijri,
	})
	if err != nil {
		return errors.New("encode payload")
	}
	h := http.Header{"Content-Type": {"application/json"}}
	if w.token != "" {
		h.Set("Authorization", "Bearer "+w.token)
	}
	return w.withRetry(ctx, func() (bool, error) {
		code, _, err := w.post(ctx, w.url, h, payload)
		if err != nil {
			return true, err
		}
		return classify(code)
	})
}
