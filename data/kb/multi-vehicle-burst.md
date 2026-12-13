# Multi-vehicle burst

**Rule:** `multi_vehicle_burst` · **Severity:** high · **Cooldown:** ten minutes

This alert fires when three or more distinct vehicles pass a controlled zone within ten seconds. It only applies to controlled zones such as the main gate and basement exit; the always-open perimeter street does not produce this alert. A burst can be a normal shift change, a convoy, or a coordinated entry. The rule reports the pattern, not the intent.

## Response

1. Open the gate footage and confirm how many vehicles actually crossed the controlled line. Count distinct vehicles, not detections; a single car seen across several frames is still one vehicle.
2. Compare the burst with the expected delivery or contractor schedule.
3. Ask the gate guard to confirm each vehicle's entry approval. If one vehicle is unexplained, hold that vehicle and let the others proceed.
4. Check whether the burst coincides with an after-hours vehicle alert. If both fire, treat the burst as the primary description and reference the after-hours rule in the incident note.
5. Record the arrival times, vehicle colours and the order of entry.

## Notes

The ten-second window is measured from the first vehicle, not from the alert time. A slow queue that takes longer than ten seconds is not a burst; handle it as individual after-hours vehicle events. Do not count the same vehicle twice because it stopped and moved again inside the window.
