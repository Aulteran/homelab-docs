package notify

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"strconv"
	"time"
)

const discordMaxContent = 2000

type discord struct {
	base
	url string
}

// NewDiscord returns a notifier for a Discord webhook URL. A 429 response is
// honoured once (retry_after). c may be nil.
func NewDiscord(webhookURL string, c *http.Client) Notifier {
	return &discord{base: newBase(c), url: webhookURL}
}

func (d *discord) Name() string { return "discord" }

func (d *discord) Send(ctx context.Context, m Message) error {
	content := m.Title
	if m.Body != "" {
		content = "**" + m.Title + "**\n" + m.Body
	}
	if r := []rune(content); len(r) > discordMaxContent {
		content = string(r[:discordMaxContent])
	}
	payload, err := json.Marshal(map[string]any{
		"username": "Waqt", "content": content,
		// Never ping @everyone, roles or users, whatever the message contains.
		"allowed_mentions": map[string]any{"parse": []string{}},
	})
	if err != nil {
		return errors.New("encode payload")
	}
	h := http.Header{"Content-Type": {"application/json"}}
	limited := false
	return d.withRetry(ctx, func() (bool, error) {
		code, body, err := d.post(ctx, d.url, h, payload)
		if err != nil {
			return true, err
		}
		if code == http.StatusTooManyRequests && !limited {
			limited = true
			return true, &waitError{d: retryAfter(body), err: &statusError{code}}
		}
		return classify(code)
	})
}

// retryAfter reads Discord's {"retry_after": seconds} body (float), capped.
func retryAfter(body []byte) time.Duration {
	var v struct {
		RetryAfter json.Number `json:"retry_after"`
	}
	wait := time.Second
	if json.Unmarshal(body, &v) == nil {
		if f, err := strconv.ParseFloat(v.RetryAfter.String(), 64); err == nil && f > 0 {
			wait = time.Duration(f * float64(time.Second))
		}
	}
	if wait > maxRateWait {
		wait = maxRateWait
	}
	return wait
}
