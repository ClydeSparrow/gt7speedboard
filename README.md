# SpeedBoard for GT7

A dashboard and race engineer for Gran Turismo 7. It reads the telemetry of your PlayStation, shows your time difference, tyres and fuel while you race, and tells you where you lose time.

![Drive, with time difference, tyres, fuel and what the engineer says](doc/app-drive.png)

## Start

You need [uv](https://docs.astral.sh/uv/), and a computer in the same network as the PlayStation.

```bash
uv sync
uv run python speedboard.py
```

Press `,` and enter the address of your PlayStation, which it shows under Settings, Network, Connection Status. Then start driving.

To try it without a PlayStation, play a recorded file: `uv run python speedboard.py --replay FILE --data FOLDER`

## Drive

On the straights you see the time difference to your best lap, tyre temperatures, fuel and position. Before a corner, a tip from your last lap and a countdown to the braking point take over the screen.

| Tip | Countdown |
|---|---|
| ![Tip: brake 10 m later in turn 1](doc/app-tip.png) | ![Two seconds to the braking point](doc/app-countdown.png) |

During a pit stop you see how much fuel you need, whether the tyres are new and how many places you lost.

![Pit stop](doc/app-pit.png)

## Engineer

A voice tells you corner tips, lap times, when to stop for fuel and how much to add, and praises you when a corner with a tip went better. It uses the voice of macOS and the sound output selected there, so it only works on a Mac.

## Review

Where a lap gained or lost time, corner by corner, compared with your best lap or any other lap of the session.

![Review of a lap](doc/app-review.png)

From five valid laps on, the possible lap shows what you could already do, and which corners cost you time again and again.

![Possible lap](doc/app-possible-lap.png)

Fuel and tyres for each stint of a race:

![Fuel and tyres](doc/app-fuel-tyres.png)

## Home

Every valid lap is saved. Your best one for the track and car is the target next time. Open an earlier session to look at it in Review and to use its laps for the tips.

![Home](doc/app-home.png)

## Keys

The most important ones are also at the bottom of each screen.

| Key | Where | Does |
|---|---|---|
| `1` `2` `3`, `←` `→` | everywhere | Home, Drive, Review |
| `Space` | everywhere | Drive, or Review when on Drive |
| `I` | everywhere | instructions on the screen on or off |
| `M` | everywhere | engineer on or off |
| `R` | everywhere | start or stop recording everything the PlayStation sends |
| `,` | everywhere | settings |
| `↑` `↓` `Enter` | Home | choose and open an earlier session |
| `U` | Home | unload it |
| `↑` `↓` | Review | choose a lap |
| `C` | Review | compare with another lap |
| `X` | Review | reject a lap, or take it back |
| `P` | Review | possible lap |
| `F` | Review | fuel and tyres |
| `S` | Review | switch between the opened and the current session |

## Other tools

### gt7playbackserver

Can act as a virtual PlayStation running GT7 to serve pre-recorded telemetry data to any app that can receive it. Use 127.0.0.1 as the PlayStation IP address to connect to the playback server.

![Playback server](doc/playbackserver.png)

### graphicallapcomparison

Load two pre-recorded laps and compare them in a visual way.

- Racing lines
- Brake points
- Speed
- Throttle
- Time gains/losses
- Gears

Drag the track around with the mouse and use the mouse wheel to zoom. Keyboard shortcuts to show or hide elements are listed in the top right corner.

#### Racing line
![Racing line](doc/raceline.png)
![Racing line](doc/raceline2.png)
#### Brake points
![Brake points](doc/brakepoints.png)
![Brake points](doc/timeatbrakepoints.png)
#### Throttle
![Throttle](doc/throttle.png)
#### Time gains/losses
![Time gains and losses](doc/timegains.png)
#### Gears
![Gears](doc/gearpoints.png)
#### Details
![Details](doc/details.png)
#### Modern art
![Modern art](doc/modernart.png)

### gt7toxl/gt7tocsv

Command line tools to export gt7 telemetry data to XLSX or CSV tables.

## Credits

A fork of [profittlich/gt7speedboard](https://github.com/profittlich/gt7speedboard), with a new app for the dashboard. The track files and the other tools come from there.

## License

Licensed under the GNU General Public License Version 3 (see LICENSE file).

Based on code from https://github.com/Bornhall/gt7telemetry and https://github.com/snipem/gt7dashboard.

