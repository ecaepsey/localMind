# Troubleshooting connection problems

## ERR_CONNECTION_TIMEOUT

The browser shows ERR_CONNECTION_TIMEOUT when the server does not answer in time. Check that the server is running (`systemctl status shopd`), that port 8443 is open in the firewall, and that the client network is not blocking outgoing connections. On busy days, a timeout can also mean the server is overloaded: look at CPU usage first.

## HTTP 502 Bad Gateway

A 502 Bad Gateway page comes from the reverse proxy (nginx) when the application behind it is down or crashed. Restart the application service, then read the last 100 lines of the application log. Repeated 502 errors right after a deployment usually mean the new version fails to start because of a configuration error.

## DatabaseConnectionException

If the application log contains `DatabaseConnectionException`, the application cannot reach PostgreSQL. Verify that the database service is running, that `DATABASE_URL` points to the right host, and that the password has not expired. The application retries the connection every 5 seconds, so the error disappears on its own once the database is back.

## Expired certificates

Browsers show SSL_ERROR_EXPIRED_CERT or "Your connection is not private" when the TLS certificate has expired. Certificates are renewed automatically 30 days before expiry; if renewal failed, run the renewal job manually and reload nginx.

## DNS problems

When the shop domain does not resolve at all, check the DNS records at the registrar. Changes to DNS records can take up to 24 hours to propagate.
