"""Capture GT7 telemetry (heartbeat A/B/~) and check the extended fields.

    uv run python tools/capture_telemetry.py record <ps_ip> --heartbeat B --out b.cap
    uv run python tools/capture_telemetry.py check b.cap

File format: repeated records of a 2-byte little-endian length + raw encrypted packet.
Stop the SpeedBoard app first: both use UDP port 33740.
Extended field offsets come from upstream src/cardata/TelemetryPointGT7.cpp (unverified on hardware).
"""
import argparse
import socket
import statistics
import struct
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sb.crypt import salsa20_dec  # noqa: E402

SEND_PORT = 33739
RECEIVE_PORT = 33740
HEARTBEAT_INTERVAL_S = 10.0
REPORT_INTERVAL_S = 1.0
SOCKET_TIMEOUT_S = 0.5
MAX_DATAGRAM = 2048
LENGTH_PREFIX = struct.Struct("<H")
PACKET_RATE_HZ = 59.94

# Base fields (same offsets as sb/gt7telepoint.py)
OFF_ANGVEL_Y = 0x30  # GT7 is Y-up, so rotation about the vertical axis is Y
OFF_CAR_SPEED = 0x4C  # m/s
OFF_PACKAGE_ID = 0x70
OFF_LAP = 0x74
OFF_THROTTLE = 0x91
OFF_BRAKE = 0x92
BYTE_TO_PERCENT = 1 / 2.55
MS_TO_KMH = 3.6

# Plausibility thresholds
MIN_SPEED_KMH = 50.0
STRAIGHT_YAW_RATE = 0.02  # rad/s
CORNER_YAW_RATE = 0.2  # rad/s
MIN_SAMPLES = 50
STRAIGHT_RATIO_LIMIT = 0.1
SIGN_AGREEMENT_LIMIT = 0.85
CORR_PASS = 0.5
CORR_FAIL = 0.2
PEDAL_CORR_PASS = 0.9
SURGE_WINDOW = 6  # packets used for the speed derivative


@dataclass(frozen=True)
class ExtField:
    name: str
    offset: int
    fmt: str
    min_size: int  # smallest datagram size that contains the field


B_SIZE, TILDE_SIZE = 316, 344
EXT_FIELDS = [
    ExtField("steer_rot", 0x128, "<f", B_SIZE),
    ExtField("steer_vel", 0x12C, "<f", B_SIZE),
    ExtField("sway", 0x130, "<f", B_SIZE),
    ExtField("heave", 0x134, "<f", B_SIZE),
    ExtField("surge", 0x138, "<f", B_SIZE),
    ExtField("filt_throttle", 0x13C, "<B", TILDE_SIZE),
    ExtField("filt_brake", 0x13D, "<B", TILDE_SIZE),
    ExtField("unk_13e", 0x13E, "<B", TILDE_SIZE),
    ExtField("unk_13f", 0x13F, "<B", TILDE_SIZE),
    ExtField("torque_0", 0x140, "<f", TILDE_SIZE),
    ExtField("torque_1", 0x144, "<f", TILDE_SIZE),
    ExtField("torque_2", 0x148, "<f", TILDE_SIZE),
    ExtField("torque_3", 0x14C, "<f", TILDE_SIZE),
    ExtField("energy_recovery", 0x150, "<f", TILDE_SIZE),
    ExtField("unk_154", 0x154, "<f", TILDE_SIZE),
]


@dataclass
class Sample:
    package_id: int
    speed_kmh: float
    yaw_rate: float
    throttle: float
    brake: float
    lap: int
    ext: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class CheckResult:
    name: str
    verdict: str  # PASS / FAIL / INCONCLUSIVE
    detail: str


# ---------------------------------------------------------------- record

def heartbeat_target(ps_ip: str) -> tuple[str, int]:
    return (ps_ip, SEND_PORT)


def parse_sample(plain: bytes) -> Sample:
    ext = {f.name: struct.unpack_from(f.fmt, plain, f.offset)[0]
           for f in EXT_FIELDS if len(plain) >= f.min_size}
    return Sample(
        package_id=struct.unpack_from("<i", plain, OFF_PACKAGE_ID)[0],
        speed_kmh=struct.unpack_from("<f", plain, OFF_CAR_SPEED)[0] * MS_TO_KMH,
        yaw_rate=struct.unpack_from("<f", plain, OFF_ANGVEL_Y)[0],
        throttle=plain[OFF_THROTTLE] * BYTE_TO_PERCENT,
        brake=plain[OFF_BRAKE] * BYTE_TO_PERCENT,
        lap=struct.unpack_from("<h", plain, OFF_LAP)[0],
        ext=ext,
    )


@dataclass
class RecordStats:
    total: int = 0
    decrypt_ok: int = 0
    window_packets: int = 0
    last_size: int = 0
    last_sample: Sample | None = None


def handle_packet(raw: bytes, out, stats: RecordStats) -> None:
    out.write(LENGTH_PREFIX.pack(len(raw)) + raw)
    stats.total += 1
    stats.window_packets += 1
    stats.last_size = len(raw)
    plain = salsa20_dec(raw)
    if not plain:
        return
    stats.decrypt_ok += 1
    stats.last_sample = parse_sample(bytes(plain))


def live_line(stats: RecordStats, elapsed_s: float) -> str:
    sample = stats.last_sample
    speed = f"{sample.speed_kmh:6.1f} km/h lap {sample.lap}" if sample else "no decoded packet yet"
    rate = stats.window_packets / elapsed_s
    return (f"{rate:5.1f} pkt/s | size {stats.last_size} | "
            f"decrypt ok {stats.decrypt_ok}/{stats.total} | {speed}")


def record(args: argparse.Namespace) -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", RECEIVE_PORT))
    sock.settimeout(SOCKET_TIMEOUT_S)
    stats = RecordStats()
    next_beat = next_report = last_report = time.monotonic()
    try:
        with open(args.out, "wb") as out:
            while True:
                now = time.monotonic()
                if now >= next_beat:
                    sock.sendto(args.heartbeat.encode(), heartbeat_target(args.ps_ip))
                    next_beat = now + HEARTBEAT_INTERVAL_S
                receive_once(sock, out, stats)
                if now >= next_report:
                    print(live_line(stats, now - last_report), flush=True)
                    stats.window_packets, last_report = 0, now
                    next_report = now + REPORT_INTERVAL_S
    except KeyboardInterrupt:
        print(f"\nStopped. packets {stats.total}, decrypt ok {stats.decrypt_ok}, file {args.out}")
    return 0


def receive_once(sock: socket.socket, out, stats: RecordStats) -> None:
    try:
        raw, _ = sock.recvfrom(MAX_DATAGRAM)
    except socket.timeout:
        return
    handle_packet(raw, out, stats)


# ---------------------------------------------------------------- check

def read_records(path: str) -> list[bytes]:
    data = Path(path).read_bytes()
    records, pos = [], 0
    while pos + LENGTH_PREFIX.size <= len(data):
        (length,) = LENGTH_PREFIX.unpack_from(data, pos)
        pos += LENGTH_PREFIX.size
        records.append(data[pos:pos + length])
        pos += length
    return records


def load_samples(path: str) -> tuple[list[Sample], int, int]:
    """Return samples of the dominant packet size, total records, decrypt failures."""
    records = read_records(path)
    sizes = [len(r) for r in records]
    dominant = max(set(sizes), key=sizes.count) if sizes else 0
    samples, failures = [], 0
    for raw in (r for r in records if len(r) == dominant):
        plain = salsa20_dec(raw)
        if plain:
            samples.append(parse_sample(bytes(plain)))
        else:
            failures += 1
    return samples, len(records), failures


def safe_corr(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < MIN_SAMPLES:
        return None
    try:
        return statistics.correlation(xs, ys)
    except statistics.StatisticsError:  # constant input
        return None


def verdict_from_corr(name: str, corr: float | None, passing: float, detail: str) -> CheckResult:
    if corr is None:
        return CheckResult(name, "INCONCLUSIVE", f"not enough variation/samples; {detail}")
    text = f"corr={corr:+.3f}; {detail}"
    if abs(corr) >= passing:
        return CheckResult(name, "PASS", text)
    if abs(corr) < CORR_FAIL:
        return CheckResult(name, "FAIL", text)
    return CheckResult(name, "INCONCLUSIVE", text)


def column(samples: list[Sample], name: str) -> list[float]:
    return [s.ext[name] for s in samples]


def check_straight(samples: list[Sample]) -> CheckResult:
    name = "steering ~ 0 on straights"
    steer = [abs(s.ext["steer_rot"]) for s in samples]
    straight = [abs(s.ext["steer_rot"]) for s in samples
                if s.speed_kmh > MIN_SPEED_KMH and abs(s.yaw_rate) < STRAIGHT_YAW_RATE]
    if len(straight) < MIN_SAMPLES:
        return CheckResult(name, "INCONCLUSIVE", f"only {len(straight)} straight samples")
    p95 = sorted(steer)[int(0.95 * len(steer))]
    median = statistics.median(straight)
    ok = p95 > 0 and median < STRAIGHT_RATIO_LIMIT * p95
    return CheckResult(name, "PASS" if ok else "FAIL",
                       f"median|steer| on straights={median:.4f}, p95|steer| overall={p95:.4f}, n={len(straight)}")


def check_sign(samples: list[Sample]) -> CheckResult:
    name = "steering sign vs yaw rate in corners"
    corners = [s for s in samples if s.speed_kmh > MIN_SPEED_KMH and abs(s.yaw_rate) > CORNER_YAW_RATE
               and s.ext["steer_rot"] != 0]
    if len(corners) < MIN_SAMPLES:
        return CheckResult(name, "INCONCLUSIVE", f"only {len(corners)} corner samples")
    same = sum((s.ext["steer_rot"] > 0) == (s.yaw_rate > 0) for s in corners) / len(corners)
    ok = max(same, 1 - same) >= SIGN_AGREEMENT_LIMIT
    convention = "same sign" if same >= 0.5 else "opposite sign (convention flipped)"
    return CheckResult(name, "PASS" if ok else "FAIL", f"agreement={same:.2%} -> {convention}, n={len(corners)}")


def check_sway(samples: list[Sample]) -> CheckResult:
    lateral = [s.speed_kmh / MS_TO_KMH * s.yaw_rate for s in samples]
    corr = safe_corr(column(samples, "sway"), lateral)
    return verdict_from_corr("sway vs speed*yaw rate", corr, CORR_PASS, "lateral accel proxy")


def check_surge(samples: list[Sample]) -> CheckResult:
    pairs = [(a, b) for a, b in zip(samples, samples[SURGE_WINDOW:])
             if b.package_id - a.package_id == SURGE_WINDOW]
    accel = [(b.speed_kmh - a.speed_kmh) / MS_TO_KMH * PACKET_RATE_HZ / SURGE_WINDOW for a, b in pairs]
    surge = [(a.ext["surge"] + b.ext["surge"]) / 2 for a, b in pairs]
    corr = safe_corr(surge, accel)
    return verdict_from_corr("surge vs d(speed)/dt", corr, CORR_PASS, f"{len(pairs)} windows")


def check_pedal(samples: list[Sample], ext_name: str, raw_name: str) -> CheckResult:
    raw = [getattr(s, raw_name) for s in samples]
    filtered = [v * BYTE_TO_PERCENT for v in column(samples, ext_name)]
    corr = safe_corr(filtered, raw)
    return verdict_from_corr(f"{ext_name} vs raw {raw_name}", corr, PEDAL_CORR_PASS, "")


def field_stats(samples: list[Sample]) -> list[str]:
    lines = []
    for f in EXT_FIELDS:
        if f.name not in samples[0].ext:
            continue
        values = column(samples, f.name)
        lines.append(f"  {f.name:16s} 0x{f.offset:03X} {f.fmt}  min {min(values):12.4f}  "
                     f"max {max(values):12.4f}  mean {statistics.fmean(values):12.4f}")
    return lines


def run_checks(samples: list[Sample]) -> list[CheckResult]:
    results: list[CheckResult] = []
    if "steer_rot" in samples[0].ext:
        results += [check_straight(samples), check_sign(samples),
                    check_sway(samples), check_surge(samples)]
    if "filt_throttle" in samples[0].ext:
        results += [check_pedal(samples, "filt_throttle", "throttle"),
                    check_pedal(samples, "filt_brake", "brake")]
    return results


def check(args: argparse.Namespace) -> int:
    samples, total, failures = load_samples(args.file)
    print(f"records {total}, decoded {len(samples)}, decrypt failures {failures}")
    if not samples:
        print("Nothing decoded.")
        return 1
    if not samples[0].ext:
        print("No extended fields present (296-byte packets). Record with --heartbeat B or '~'.")
        return 0
    print("Extended field statistics:")
    print("\n".join(field_stats(samples)))
    print("Plausibility checks:")
    for r in run_checks(samples):
        print(f"  [{r.verdict}] {r.name}: {r.detail}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("record", help="capture packets from a PlayStation")
    rec.add_argument("ps_ip")
    rec.add_argument("--heartbeat", choices=["A", "B", "~"], required=True)
    rec.add_argument("--out", required=True)
    rec.set_defaults(func=record)
    chk = sub.add_parser("check", help="decrypt a capture and test the extended fields")
    chk.add_argument("file")
    chk.set_defaults(func=check)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
