# Low battery

**Rule:** `battery_low` · **Severity:** high · **Cooldown:** ten minutes

This alert fires when the drone battery falls below 20 percent. The reserve exists to cover the return flight, a headwind, and a short hover while the operator confirms the landing area. It is not extra patrol time.

## Response

1. Stop the patrol task. Do not start a new leg or extend the current one to finish a sweep.
2. Turn the drone toward the dock or the nearest safe landing point on the shortest safe route.
3. Confirm the landing area is clear and that no person or vehicle has entered it.
4. Land, power down, and put the battery on charge. Record the battery percentage at the moment the alert fired.
5. If the drone cannot reach the dock, land at the nearest cleared area and notify the shift supervisor. Never continue flying to preserve coverage.

## Notes

The alert is based on simulated telemetry in this project. The same threshold applies to a real aircraft: treat the first reading below 20 percent as the trigger, not an average over the leg. A temporary voltage sag under load is not a reason to ignore the alert; check the next sample and, if it is still below the reserve, land. Do not resume the patrol until the battery is back above the launch minimum.
