# Altitude out of band

**Rule:** `altitude_out_of_band` · **Severity:** high · **Cooldown:** five minutes

This alert fires when the drone leaves the approved altitude band of 30 to 120 metres. The band keeps the aircraft above obstacles and below controlled airspace. An excursion can come from a manual input, a gust, or a flight-plan error.

## Response

1. Confirm the current altitude and the trend from at least two samples. A single noisy reading is not an excursion.
2. Correct the altitude immediately: descend if above 120 metres, climb if below 30 metres while clear of obstacles.
3. Check the flight plan and the operator input. If the excursion was commanded, stop the task and re-brief the flight.
4. Confirm obstacle clearance before changing altitude near buildings, trees or the perimeter fence.
5. Record the deviation, the duration and the corrected altitude in the shift report. Notify the shift supervisor if the aircraft entered controlled airspace.

## Notes

Do not trade altitude for a better camera angle. The approved band is a safety limit, not a preference. If the drone cannot hold the band because of wind, end the patrol and land. Recurring excursions on the same leg suggest a flight-plan or telemetry fault; report it before the next launch. A low-altitude excursion over a person or vehicle is more urgent than a high one and should be treated as a near-miss.
