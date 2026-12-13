# Severity matrix

Every alert carries one of four severities. The level sets the response time, who is notified and how the incident is recorded. Severity describes the potential impact of the activity, not the confidence of the detector.

- **Critical** — an unauthorised person in a controlled area outside opening hours, or any confirmed intrusion. Respond immediately. Notify the shift supervisor and the site guard at the same time. Preserve all footage. Do not wait for a second confirmation before challenging the person remotely.
- **High** — an unauthorised vehicle, a vehicle burst at a controlled gate, a drone battery reserve breach, or an altitude excursion outside the approved band. Respond within five minutes. The guard checks the gate or the drone returns to the dock.
- **Medium** — a brief unexplained person, loitering below the dwell threshold, or a single anomalous movement that does not yet show intent. Review within fifteen minutes and keep monitoring.
- **Low** — informational events with no policy breach, such as a known worker entering during open hours. Record and move on.

When two rules fire for the same entity, keep the higher severity and reference the second rule in the incident note. Never downgrade a critical alert because the footage is ambiguous; ambiguity is a reason to look closer, not to relax the response.
