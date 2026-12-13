# After-hours vehicle

**Rule:** `after_hours_vehicle` · **Severity:** high · **Cooldown:** five minutes

This alert fires when a vehicle enters, exits or waits at a controlled zone outside its open hours. The basement exit and main gate are closed until 08:00; the perimeter street is always open. A vehicle on the street at 07:10 is therefore a perimeter observation, while a vehicle leaving the basement at 06:40 is an after-hours access event.

## Response

1. Review the evidence frame and footage. Identify the vehicle colour and body type, and the direction of travel.
2. Compare the sighting with the expected visitor and contractor log for the shift. An expected delivery is not an alert; an unexplained vehicle is.
3. Ask the gate guard to hold the vehicle if it is still on site. Do not direct a guard to stand in front of a moving vehicle.
4. If the vehicle has left, record the time, zone, direction and any visible plate in the incident log. The committed footage does not include automatic plate recognition, so never state a plate as confirmed unless a person read it.
5. Escalate a repeated or unexplained after-hours movement to the shift supervisor.

## Notes

A vehicle that enters and leaves within the same minute is still an episode. One vehicle produces one alert, not one alert per frame. Do not merge this rule with `multi_vehicle_burst`; when both fire, keep the burst alert as the higher-level description and reference the after-hours rule in the note.
