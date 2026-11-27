"""Prepare the four synthetic BTC WAVs, adding cafe noise only to D02."""
import argparse
from pathlib import Path
from shutil import copyfile

import soundfile as sf

from noise_batch_augment import decode_noise, mix, speech_mask


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean", required=True, type=Path)
    parser.add_argument("--noise", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    ids = ("D01", "D02", "D03", "D04")
    for identity in ids:
        for suffix in (".wav", ".segments.json"):
            if not (args.clean / (identity + suffix)).is_file():
                parser.error(f"Missing input for {identity}{suffix}")
    clean, rate = sf.read(args.clean / "D02.wav", dtype="float32")
    noisy, measured, _, _ = mix(
        clean, decode_noise(args.noise, rate), speech_mask(clean, rate), 15, 220002
    )
    args.out.mkdir(parents=True, exist_ok=False)
    for identity in ids:
        copyfile(args.clean / f"{identity}.segments.json", args.out / f"{identity}.segments.json")
        if identity != "D02":
            copyfile(args.clean / f"{identity}.wav", args.out / f"{identity}.wav")
    sf.write(args.out / "D02.wav", noisy, rate, subtype="PCM_16")
    print(f"D02: target SNR 15 dB, measured before PCM encoding {measured:.2f} dB")


if __name__ == "__main__":
    main()
