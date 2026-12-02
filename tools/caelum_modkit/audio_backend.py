"""Pause-capable WAV playback: Windows MCI, or a command-line player elsewhere. No GUI code, times in milliseconds."""
import ctypes
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time

from . import adx


class Mci:
    """One open WAV file, driven by MCI command strings."""
    def __init__(self, alias="caelum_player"):
        self.alias = alias

    def send(self, command):
        output = ctypes.create_unicode_buffer(128)
        error = ctypes.windll.winmm.mciSendStringW(command, output, 128, 0)
        if error:
            message = ctypes.create_unicode_buffer(256)
            ctypes.windll.winmm.mciGetErrorStringW(error, message, 256)
            raise OSError(message.value or f"MCI error {error}")
        return output.value

    def open(self, path):
        self.send(f'open "{path}" type waveaudio alias {self.alias}')
        self.send(f"set {self.alias} time format milliseconds")
        return int(self.send(f"status {self.alias} length"))

    def close(self):
        try:
            self.send(f"close {self.alias}")
        except OSError:
            pass

    def play(self, start=None):
        self.send(f"play {self.alias}" + (f" from {start}" if start is not None else ""))

    def pause(self):
        self.send(f"pause {self.alias}")

    def seek(self, target):
        self.send(f"seek {self.alias} to {target}")

    def stop(self):
        self.send(f"stop {self.alias}")

    def position(self):
        return int(self.send(f"status {self.alias} position"))

    def stopped(self):
        return self.send(f"status {self.alias} mode") == "stopped"


# First one found on PATH plays; each takes the WAV path last.
COMMANDS = (("ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"), ("pw-play",), ("paplay",), ("aplay", "-q"))
INSTALL_HINT = "Install FFmpeg (ffplay), PipeWire (pw-play), PulseAudio (paplay) or ALSA (aplay) and restart Modkit."


class ProcessPlayer:
    """A child player process: SIGSTOP pauses it, and seeking plays a WAV cut at that point."""
    def __init__(self, alias=None):
        self.process = None
        self.wav = None
        self.folder = None
        self.offset = 0
        self.began = None
        self.held = False

    @staticmethod
    def commands():
        found = [candidate for candidate in COMMANDS if shutil.which(candidate[0])]
        if not found:
            raise OSError("No audio player found. " + INSTALL_HINT)
        return found

    def open(self, path):
        self.commands()
        self.close()
        self.wav = adx.parse_wav(Path(path).read_bytes())
        self.folder = tempfile.TemporaryDirectory(prefix="caelum_play_")
        self.offset = 0
        return self.wav["samples"]*1000//self.wav["rate"]

    def kill(self):
        if self.process:
            if self.process.poll() is None:
                self.process.send_signal(signal.SIGCONT)
                self.process.kill()
            self.process.wait()
        self.process = None

    def close(self):
        self.kill()
        self.held = False
        if self.folder:
            self.folder.cleanup()
        self.folder = self.wav = None

    def spawn(self):
        frame = self.wav["channels"]*2
        first = self.offset*self.wav["rate"]//1000*frame
        cut = Path(self.folder.name)/"play.wav"
        cut.write_bytes(adx.wav_bytes(self.wav["pcm"][first:], self.wav["channels"], self.wav["rate"], None))
        for command in self.commands():
            self.process = subprocess.Popen([*command, str(cut)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                # A player with no sound server quits at once; a track can't end this soon unless it is tiny.
                if self.process.wait(timeout=.15) == 0 or first+frame*self.wav["rate"]//4 >= len(self.wav["pcm"]):
                    break
            except subprocess.TimeoutExpired:
                break
            self.process = None
        if not self.process:
            raise OSError("No audio player could reach a sound device. " + INSTALL_HINT)
        self.began = time.monotonic()

    def play(self, start=None):
        if start is not None:
            self.kill()
            self.offset = start
            self.held = False
        if self.held and self.process and self.process.poll() is None:
            self.process.send_signal(signal.SIGCONT)
            self.began = time.monotonic()
        else:
            self.kill()
            self.spawn()
        self.held = False

    def pause(self):
        if self.process and self.process.poll() is None:
            self.process.send_signal(signal.SIGSTOP)
            self.offset = self.position()
            self.held = True

    def seek(self, target):
        self.kill()
        self.offset = target
        self.held = False

    def stop(self):
        self.kill()
        self.offset = 0
        self.held = False

    def position(self):
        if self.held or not self.process:
            return self.offset
        return self.offset+int((time.monotonic()-self.began)*1000)

    def stopped(self):
        return not self.held and (self.process is None or self.process.poll() is not None)


def create(alias="caelum_player"):
    return Mci(alias) if os.name == "nt" else ProcessPlayer(alias)
