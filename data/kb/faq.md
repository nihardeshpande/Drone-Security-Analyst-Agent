# FAQ

**How often is the footage sampled?** Two frames per second. A person visible for less than half a second may appear in only one frame, which is why brief sightings are still reviewed.

**Why did an after-hours alert fire at 06:40?** The basement exit is closed until 08:00. The clock in the footage is before opening, so a person or vehicle there is after hours. The perimeter street is always open and is judged differently.

**Why is one car sometimes two entities?** Entity memory merges per zone. The same vehicle seen at the basement exit and later at the main gate stays two entities because there is no cross-zone identity evidence.

**Can the system read a licence plate or identify a face?** No. Captions describe visible objects and colours only. Never record a plate or identity as confirmed unless a person verified it.

**What does "General guidance, not from site data" mean?** The assistant could not find a strong site or knowledge-base passage, so it gave a short security answer from general practice. It is not evidence about this site.

**Why did the assistant refuse a question?** It only answers security and site questions. Off-topic requests are declined with example questions.

**What happens when the API key is missing or the quota is exhausted?** The assistant returns an extractive answer built from retrieved passages and deterministic tools. The dashboard, alerts, reports and search work without a key.

**How do I open a report from the assistant?** Ask for a report by zone or alert, for example "generate a report for the main gate" or "incident report for alert 3". The reply includes an Open report link.

**How current is the data?** The app reads the committed SQLite snapshot from the offline pipeline. It is not a live drone feed.

**Are timestamps local?** All timestamps are UTC.
