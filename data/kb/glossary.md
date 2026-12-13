# Glossary

**Alert** — one episode of a rule firing for an entity in a zone. It has a severity, first and last timestamp, frame count and evidence frame.

**Alert episode** — consecutive sightings of the same entity and rule within the episode gap. A longer gap starts a new episode and a new alert.

**Leg** — one patrol segment tied to a source clip. Leg A is the perimeter street drone pass; leg B is the basement exit camera; leg C is the main gate camera.

**Zone** — a named patrol area: `perimeter_street`, `basement_exit`, `main_gate`. Zone schedules decide whether an after-hours rule applies.

**Detection** — a person or vehicle found in a frame by the offline vision pass, with a label, colour, bounding box and confidence.

**Entity** — a group of detections merged by zone, time and distinguishing features. Entity memory counts visits and keeps a best-frame thumbnail.

**Frame** — one sampled image, two per second. Video offset is the time from the start of the leg's clip.

**Severity** — critical, high, medium or low. It describes potential impact, not detector confidence.

**Rule** — a deterministic check in the rule engine, such as `after_hours_person` or `loitering`.

**Evidence frame** — the frame stored with an alert and shown as its thumbnail.

**Tool trace** — the deterministic tool or cache step used to compose an answer. It is visible in the assistant response for auditability.

**KB chunk** — one passage retrieved by the assistant from the knowledge base or from generated site data.

**Citation** — an `S#` marker in an assistant answer that maps to a retrieved chunk and a working link.
