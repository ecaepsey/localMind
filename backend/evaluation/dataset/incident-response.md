# Incident response procedure

## Severity levels

- SEV1: the shop cannot take payments or the website is down for all customers. Response within 15 minutes, around the clock.
- SEV2: a major feature is broken for many customers, but payments work. Response within 1 hour during business hours.
- SEV3: a minor problem with a workaround. Handled in the normal ticket queue.

## Who to call

For SEV1 incidents call the on-call engineer at +7 700 000 00 00. The on-call rotation changes every Monday at 10:00. If the on-call engineer does not answer within 10 minutes, call the IT manager.

## During an incident

Open a dedicated chat channel, appoint one incident lead and post an update to the channel every 30 minutes. Do not deploy unrelated changes while an incident is open.

## Postmortem

Every SEV1 and SEV2 incident needs a written postmortem within 5 working days. The postmortem describes the timeline, the root cause and the follow-up actions, without blaming individuals.
