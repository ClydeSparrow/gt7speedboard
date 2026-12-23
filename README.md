# SpeedBoard for GT7
A dashboard for Gran Turismo 7. Also includes a graphical lap comparison tool and a playback server.

## Apps

### SpeedBoard for GT7

The dashboard for racing. Start it with `uv run python speedboard.py`, and enter the address of your PS5 once in the settings (`,`).

- **Home:** connection, best laps by track and car, recent sessions. Open an earlier session to look at it in Review and to use its laps for the tips
- **Drive:** time difference to your best lap, tyre temperatures, fuel, position. Tips, a countdown and the braking point take over the screen before a corner, and `I` turns them off. During a pit stop it shows how much fuel you need and whether the tyres are new
- **Engineer:** says corner tips, praise when a corner with a tip went better, lap times, fuel and pit calls through the sound output of the Mac. `M` turns the voice off and on
- **Review:** where a lap gained or lost time, compared with any other lap of the session, and fuel and tyres per stint

Every valid lap is saved, and your best one for the track and car is the target next time. The keys are listed at the bottom of each screen.

To try it without a PlayStation: `uv run python speedboard.py --replay FILE --data FOLDER`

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
![Brake poiunts](doc/brakepoints.png)
![Brake poiunts](doc/timeatbrakepoints.png)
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

## License

Licensed under the GNU General Public License Version 3 (see LICENSE file).

Based on code from https://github.com/Bornhall/gt7telemetry and https://github.com/snipem/gt7dashboard.

