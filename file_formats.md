# File formats for GT7 telemetry and configuration

## Telemetry

All telemetry file formats consist of sequences of telemetry packages. Packages are stored exactly as they arrived from the PlayStation (i.e. encrypted), without separators or length fields. The differences between the formats lie in the assumptions about the content of the packages.

### Package sizes

A package is either 296 or 344 bytes long, depending on the heartbeat that requested it:

- 296 bytes (heartbeat `A`): recordings from older SpeedBoard versions.
- 344 bytes (heartbeat `~`): current recordings. The first 296 bytes have the same layout as the short package. The rest adds (little-endian):

| Offset | Type | Content |
| --- | --- | --- |
| 0x128 | float32 | Steering angle in radians, saturates at ±pi |
| 0x12C | float32 | Steering velocity |
| 0x130 | float32 | Sway |
| 0x134 | float32 | Heave |
| 0x138 | float32 | Surge |
| 0x13C | uint8 | Filtered throttle (0-255) |
| 0x13D | uint8 | Filtered brake (0-255) |
| 0x13E-0x157 | | Not identified; kept as is |

One file can mix both sizes (e.g. an optimized lap built from an old reference lap and new laps), so readers must detect the size of every package. The two sizes use different decryption constants, so only the right size decrypts to the magic number 0x47375330. Unencrypted packages are also accepted; their size follows from where the next package starts or the file ends. See `iterPackets()` in `sb/packets.py`.

SpeedBoard versions without 344-byte support cannot read files that contain 344-byte packages.

### .gt7 files

Raw telemetry streams as they arrive from the PlayStation. They can start and stop at any point in the stream and will also include paused or out-of-race packages.

### .gt7lap files

Telemetry data for exactly one lap. The first package is the last data point from the previous lap and the last package is the first data point from the following lap. This can be useful, because the finish line is crossed between the last and first telemetry points of two consecutive laps. The 'following' data point is especially useful, because it contains the official lap time of the stored lap. 'Preceeding' and 'following' packages can be identified by their current_lap entry. When working with multiple laps, be careful not to create duplicate packages by not considering 'preceeding' and 'following' entries correctly. Paused and out-of-race packages are not present in .gt7lap files. 

### .gt7laps files

Like .gt7lap files, but containing multiple laps. There are no duplicate packages in .gt7laps files. Extra 'preceeding' and 'following' packages (see above) exist only at the very start and end of the file.

### .gt7track files

Like .gt7lap files, but with fewer packages. Only packages that are significant to the shape of the racing line or track are stored. Two consecutive packages do not necessarily have consecutive package_ids (are rarely will). However, two consecutive packages are never further than 50m apart.

## Configuration

TBD
