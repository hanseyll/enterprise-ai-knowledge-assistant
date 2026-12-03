# Incident Response Runbook

## Severity Levels

- SEV1: complete outage of a customer-facing product or confirmed data breach.
- SEV2: major degradation affecting many customers, or a security vulnerability being actively exploited.
- SEV3: partial degradation with a workaround available.
- SEV4: minor issue with no customer impact.

## Paging and Response Times

For SEV1 incidents the on-call engineer must acknowledge the page within 5 minutes and an incident commander must be assigned within 15 minutes. For SEV2 incidents the acknowledgement target is 15 minutes. SEV3 and SEV4 incidents are handled during business hours.

## Communication

During a SEV1 or SEV2 incident the incident commander posts status updates in the #incidents channel every 30 minutes, and the customer status page is updated at least every hour. Customer communication is approved by the support lead.

## Roles

The incident commander coordinates the response and makes decisions. The communications lead handles internal and external updates. Subject-matter experts investigate and mitigate. One person must not hold the incident commander and communications roles at the same time during a SEV1.

## After the Incident

A blameless postmortem is mandatory for every SEV1 and SEV2 incident and must be published within 5 business days. The postmortem documents the timeline, root cause, impact, and follow-up actions with owners and due dates. Follow-up actions from SEV1 postmortems must be completed within 30 days.

## Data Breaches

If personal data may have been exposed, the security team and the Data Protection Officer must be informed immediately, because regulators may have to be notified within 72 hours.
