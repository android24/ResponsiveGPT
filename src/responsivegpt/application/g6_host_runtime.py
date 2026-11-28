"""Host sleep protection and elapsed time for an owned G6 batch."""
from contextlib import contextmanager
import os
import re
import subprocess
import sys
import time

from ..infrastructure.request_ledger import RequestUnresolved

MIN_BATTERY_PERCENT = 20


def require_external_power():
    """Engineering reserve against the observed 1%-battery forced sleep."""
    try:
        result = subprocess.run(['/usr/bin/pmset', '-g', 'batt'], capture_output=True,
                                text=True, timeout=3, check=True)
        source = re.search(r"^Now drawing from '([^']+)'", result.stdout)
        batteries = re.findall(r'^\s+-InternalBattery[^\n]*?\b(\d{1,3})%;',
                               result.stdout, re.MULTILINE)
        if source is None or len(batteries) != 1 or not 0 <= int(batteries[0]) <= 100:
            raise ValueError('Unrecognized host power inventory')
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RequestUnresolved('Cannot verify G6 external power and battery reserve') from exc
    snapshot = dict(source=source[1], battery_percent=int(batteries[0]),
                    minimum_battery_percent=MIN_BATTERY_PERCENT)
    if snapshot['source'] != 'AC Power' or snapshot['battery_percent'] < MIN_BATTERY_PERCENT:
        raise RequestUnresolved('G6 requires AC Power and battery reserve at least 20%')
    return snapshot


def wall_seconds():
    """Monotonic elapsed time that includes system suspend."""
    if sys.platform == 'darwin':
        return time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
    if hasattr(time, 'CLOCK_BOOTTIME'):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    raise PermissionError('No suspend-inclusive clock for G6')


def sleep_offset():
    return wall_seconds() - time.monotonic()


def verify_awake(protection):
    if sleep_offset() - protection['initial_sleep_offset_s'] > 2:
        raise RequestUnresolved('Host suspend detected during the owned G6 batch')
    try:
        os.kill(protection['caffeinate_pid'], 0)
    except ProcessLookupError:
        raise RequestUnresolved('G6 sleep protection process exited') from None
    require_external_power()


@contextmanager
def hold_awake():
    if sys.platform != 'darwin':
        raise PermissionError('This G6 execution requires verified macOS sleep protection')
    power = require_external_power()
    command = ['/usr/bin/caffeinate', '-i', '-s', '-w', str(os.getpid())]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = wall_seconds() + 3
        required = {'PreventUserIdleSystemSleep', 'PreventSystemSleep'}
        while wall_seconds() < deadline and process.poll() is None:
            result = subprocess.run(['/usr/bin/pmset', '-g', 'assertions'],
                                    capture_output=True, text=True, timeout=3, check=True)
            owned = [line for line in result.stdout.splitlines()
                     if re.search(rf'\bpid\s+{process.pid}\(caffeinate\)', line)]
            if all(any(name in line for line in owned) for name in required):
                yield dict(caffeinate_pid=process.pid, assertions=sorted(required),
                           initial_sleep_offset_s=sleep_offset(), initial_power=power)
                return
            time.sleep(.05)
        raise PermissionError('G6 could not verify both owned macOS sleep assertions')
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
