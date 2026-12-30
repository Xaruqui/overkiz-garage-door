# Overkiz Garage Door

A small companion for the [Overkiz integration](https://www.home-assistant.io/integrations/overkiz) of Home Assistant, for garage doors and gates with an io-homecontrol motor (Somfy TaHoma and similar).

It does not replace Overkiz. It uses the connection Overkiz already has, so there is no second login.

## What it does

**Shows the real state sooner.** Some io motors do not tell the gateway when the door is moved with a remote control or a wall button. Home Assistant (and HomeKit) can then show an open door for an hour after it was closed. This integration asks the motor for its state regularly: by default every 30 seconds while the door is open and every 5 minutes while it is closed. The normal Overkiz entities are updated, so nothing else has to change.

**Optional: position in percent.** Fill in how long the door takes to open and to close, and you get an extra cover with a position. The motor only knows open, close and stop, so the position is an *estimate* based on time. It is corrected every time the door closes completely.

## Requirements

- Home Assistant 2026.12 or newer, with the Overkiz integration set up
- A door that reports whether it is open and supports the `advancedRefresh` command. RTS motors do not: they never report their state.

## Installation

1. **Settings > Marketplace**, add `https://github.com/Xaruqui/overkiz-garage-door` as a custom repository of type *Integration* and install it.
2. **Settings > Devices & services > Add integration > Overkiz Garage Door**, and choose the door.
3. For the position: **Configure**, and fill in both travel times in seconds.

## Good to know

- Asking for the state does not move the door. No question is sent while Overkiz is moving it.
- For a partial position, Home Assistant sends *stop* at the right moment. If Home Assistant or the network fails at that moment, the door continues to the end, as with a normal open or close. Keep the safety devices of the motor working.
- The position cover remains a garage door for HomeKit, which therefore shows only open and closed.
- `overkiz_garage_door.read_motor_data` reads internal values of the motor, for diagnosis.

Unofficial project, not affiliated with or endorsed by Somfy, Overkiz or Home Assistant. Their names are trademarks of their owners and are only used to say what this works with.
