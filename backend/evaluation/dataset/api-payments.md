# Payments API reference

## Authentication

Every request must include the header `X-Api-Key` with the secret key issued in the merchant dashboard. Keys are tied to one shop. Requests without a valid key are rejected with HTTP 401 and the error code `UNAUTHORIZED`. Rotate keys at least once a year; an old key keeps working for 24 hours after rotation so integrations can switch without downtime.

## Create a payment

`POST /api/v1/payments` creates a payment. The body contains `amount` (in minor units, for example 150000 for 1 500.00 KZT), `currency` and `order_id`. Send an `Idempotency-Key` header with a unique value per order: if the network drops and you retry, the same key returns the original payment instead of charging the customer twice.

Possible error codes:
- `PAYMENT_DECLINED`: the issuing bank refused the card. Ask the customer to use another card.
- `INSUFFICIENT_FUNDS`: not enough money on the card.
- `GATEWAY_TIMEOUT`: the bank did not answer within 30 seconds; the API returns HTTP 504. Check the payment status before retrying.

## Read a payment

`GET /api/v1/payments/{id}` returns the payment with its status: `pending`, `succeeded`, `failed` or `refunded`. Poll this endpoint at most once per second, or better, subscribe to webhooks.

## Refunds

`POST /api/v1/refunds` returns money to the customer. Pass `payment_id` and an optional `amount` for a partial refund. Refunds are possible within 180 days of the payment. A refund cannot exceed the remaining captured amount; otherwise the API answers `REFUND_EXCEEDS_PAYMENT`.

## Rate limits

Each key may send 100 requests per minute. When the limit is exceeded the API responds with HTTP 429 Too Many Requests and a `Retry-After` header saying how many seconds to wait.

## Webhooks

Configure a webhook URL to receive `payment.succeeded`, `payment.failed` and `refund.succeeded` events. Each event is signed with HMAC-SHA256 in the `X-Signature` header; verify it before trusting the event. Failed deliveries are retried for 3 days with exponential backoff.
