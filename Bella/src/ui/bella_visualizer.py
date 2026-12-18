#!/usr/bin/env python3
"""
Bella Voice Visualizer - Main Integration Script

This script integrates the Bella Voice Visualizer with the voice assistant,
providing a visual representation of Bella's voice through a floating window.

Usage:
    python bella_visualizer.py [options]

Options:
    --size SIZE           Set the size (diameter) of the visualizer in pixels
    --position X,Y        Position the visualizer at specific screen coordinates
"""

import sys
import os
import ctypes

# Surgical fix for CUDA/cuDNN library conflicts
def fix_cuda_paths():
    import site
    packages = site.getsitepackages()
    if packages:
        site_packages = packages[0]
        added_paths = []
        for lib in ['cudnn', 'cublas', 'cuda_runtime']:
            lib_path = os.path.join(site_packages, "nvidia", lib, "lib")
            if os.path.isdir(lib_path):
                added_paths.append(lib_path)
        
        for path in added_paths:
            if not os.path.isdir(path):
                continue
            for f in os.listdir(path):
                if f.startswith("libcudnn_cnn.so.9") or f.startswith("libcudnn.so.9") or \
                   f.startswith("libcublas.so.12") or f.startswith("libcublasLt.so.12"):
                    lib_full_path = os.path.join(path, f)
                    try:
                        ctypes.CDLL(lib_full_path, mode=ctypes.RTLD_GLOBAL)
                    except Exception:
                        pass

fix_cuda_paths()

import argparse

from PySide6.QtWidgets import QApplication

from audio_monitor import detect_input_source, detect_monitor_source
from audio_processor import AudioProcessor
from echo_gate import EchoGate
from system_audio_listener import SystemAudioListener
from voice_visualizer import DEFAULT_POSITION, DEFAULT_SIZE, VoiceVisualizerWindow


class BellaVisualizer:
    """Wires Bella's output audio (monitor source) and the user's mic to
    the bubble window — two independent sound taps, no engine involvement.
    Both raw streams also feed the echo gate, which separates the user's
    voice from echo of her output."""

    def __init__(self, size=None, position=DEFAULT_POSITION):
        self.app = QApplication(sys.argv)
        self.audio_processor = AudioProcessor(smoothing_factor=0.3, sample_rate=48000)
        self.mic_processor = AudioProcessor(smoothing_factor=0.3, sample_rate=48000)
        self.echo_gate = EchoGate(sample_rate=48000)
        self.system_audio_listener = None
        self.mic_listener = None
        self.visualizer = VoiceVisualizerWindow(size=size, position=position)
        self.audio_processor.intensity_updated.connect(self.visualizer.set_voice_intensity)
        self.audio_processor.bands_updated.connect(self.visualizer.set_voice_bands)
        self.mic_processor.intensity_updated.connect(self.visualizer.set_mic_intensity)
        self.echo_gate.gain_updated.connect(self.visualizer.set_echo_gain)

        monitor_source = detect_monitor_source()
        if monitor_source:
            self.system_audio_listener = SystemAudioListener(
                source=monitor_source,
                sample_rate=48000,
                chunk_size=1024,
                callback=self._on_output_chunk,
            )
        else:
            print("[Visualizer] WARNING: No monitor source available. Animation will be idle.")

        mic_source = detect_input_source()
        if mic_source:
            self.mic_listener = SystemAudioListener(
                source=mic_source,
                sample_rate=48000,
                chunk_size=1024,
                callback=self._on_mic_chunk,
            )
        else:
            print("[Visualizer] WARNING: No microphone source available. "
                  "Listening feedback will not react to your voice.")

    def _on_output_chunk(self, chunk) -> None:
        self.audio_processor.add_audio_chunk(chunk)
        self.echo_gate.add_output_chunk(chunk)

    def _on_mic_chunk(self, chunk) -> None:
        self.mic_processor.add_audio_chunk(chunk)
        self.echo_gate.add_mic_chunk(chunk)

    def show(self):
        self.visualizer.show()

    def run(self):
        self.audio_processor.start()
        self.mic_processor.start()
        self.echo_gate.start()
        print("[Visualizer] Audio processors and echo gate started.")
        if self.system_audio_listener:
            self.system_audio_listener.start()
            print("[Visualizer] System audio listener started.")
        if self.mic_listener:
            self.mic_listener.start()
            print("[Visualizer] Mic listener started.")
        try:
            return self.app.exec()
        finally:
            self.audio_processor.stop()
            self.mic_processor.stop()
            self.echo_gate.stop()
            if self.system_audio_listener:
                self.system_audio_listener.stop()
                print("[Visualizer] System audio listener stopped.")
            if self.mic_listener:
                self.mic_listener.stop()
                print("[Visualizer] Mic listener stopped.")


def parse_args():
    parser = argparse.ArgumentParser(description="Bella Voice Visualizer")
    parser.add_argument("--size", type=int, default=None,
                        help=f"Bubble size in pixels (default: saved setting, else {DEFAULT_SIZE})")
    parser.add_argument("--position", type=str,
                        default=f"{DEFAULT_POSITION[0]},{DEFAULT_POSITION[1]}",
                        help="Initial position X,Y (ignored by some Wayland compositors)")
    return parser.parse_args()


def main():
    args = parse_args()
    position = tuple(map(int, args.position.split(",")))
    viz = BellaVisualizer(size=args.size, position=position)
    viz.show()
    return viz.run()


if __name__ == "__main__":
    sys.exit(main())
