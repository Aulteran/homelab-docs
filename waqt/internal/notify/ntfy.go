package notify

import (
	"context"
	"net/http"
)

type ntfy struct {
	base
	url, token string
}

// NewNtfy returns a notifier that POSTs the message body to an ntfy topic
// URL, with an optional Bearer token. c may be nil.
func NewNtfy(topicURL, token string, c *http.Client) Notifier {
	return &ntfy{base: newBase(c), url: topicURL, token: token}
}

func (n *ntfy) Name() string { return "ntfy" }

func (n *ntfy) Send(ctx context.Context, m Message) error {
	h := http.Header{}
	h.Set("Title", headerSafe(m.Title))
	h.Set("Tags", "mosque")
	h.Set("Priority", "default")
	h.Set("Content-Type", "text/plain; charset=utf-8")
	if n.token != "" {
		h.Set("Authorization", "Bearer "+n.token)
	}
	return n.withRetry(ctx, func() (bool, error) {
		code, _, err := n.post(ctx, n.url, h, []byte(m.Body))
		if err != nil {
			return true, err
		}
		return classify(code)
	})
}
