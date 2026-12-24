# SPDX-License-Identifier: GPL-3.0-or-later
"""The camera list. Sizes in millimetres. The look numbers are typical values, not measurements."""

# sensor: full imaging area. frame: shape of the picture the camera delivers.
# shutter: 0 means 180 degrees (1 over twice the frame rate), otherwise 1/x of a second.
# look: grain, grain_size (part of the frame height), sharpness (-1 soft .. 1 crisp), bend, fringe,
#       edges, contrast, saturation, tint, fade, smear, tape, grain_color


def _cam(name, sensor, frame, lens, fstop, iso, shutter, tip, **look):
    base = dict(grain=0.0, grain_size=0.0018, sharpness=0.0, bend=0.0, fringe=0.0, edges=0.0, contrast=1.0,
                saturation=1.0, tint=(1.0, 1.0, 1.0), fade=0.0, smear=0.0, tape=0.0, grain_color=0.3)
    base.update(look)
    return dict(name=name, sensor=sensor, frame=frame, lens=lens, fstop=fstop, iso=iso, shutter=shutter, tip=tip, look=base)


CAMERAS = {
    "ALEXA35": _cam("ARRI Alexa 35", (27.99, 19.22), 27.99 / 19.22, 35.0, 2.8, 800, 0,
                    "Super 35 cinema camera, 4.6K open gate. Soft, bright and warm, with gentle contrast",
                    grain=0.08, grain_size=0.0016, sharpness=-0.14, edges=0.10, contrast=1.02, saturation=1.04,
                    tint=(1.22, 1.12, 0.98), fade=0.08),
    "RAPTOR": _cam("RED V-Raptor", (40.96, 21.60), 40.96 / 21.60, 50.0, 2.8, 800, 0,
                   "Large format cinema camera, 8K 17:9. Crisp, contrasty and cool",
                   grain=0.03, grain_size=0.0012, sharpness=0.52, edges=0.10, contrast=1.34, saturation=1.04,
                   tint=(0.94, 1.0, 1.08)),
    "VENICE2": _cam("Sony Venice 2", (35.9, 24.0), 35.9 / 24.0, 50.0, 2.8, 800, 0,
                    "Full frame cinema camera, 8.6K 3:2. Clean and cool, blue in the shadows, a touch of pink",
                    grain=0.04, grain_size=0.0013, sharpness=0.0, fringe=0.004, edges=0.22, contrast=1.12, saturation=1.22,
                    tint=(0.99, 0.965, 1.16), fade=0.03),
    "IMAX70": _cam("IMAX 70 mm", (70.41, 52.63), 1.43, 80.0, 4.0, 250, 0,
                   "15-perf 65 mm film, shown at 1.43:1. Huge frame, fine grain, deep blacks and golden light",
                   grain=0.07, grain_size=0.0010, sharpness=0.30, edges=0.22, contrast=1.44, saturation=1.16,
                   tint=(1.02, 0.93, 0.80)),
    "FX3": _cam("Sony FX3", (35.6, 23.8), 16 / 9, 35.0, 2.8, 800, 0,
                "Small full frame video camera, 16:9. Clean, crisp edges, slightly green",
                grain=0.06, grain_size=0.0014, sharpness=0.42, bend=0.012, fringe=0.004, edges=0.08, contrast=1.14,
                saturation=0.94, tint=(0.95, 1.035, 0.955), grain_color=0.5),
    "EOS5D": _cam("Canon 5D Mark IV", (36.0, 24.0), 1.5, 50.0, 2.8, 100, 125,
                  "Full frame photo camera, 3:2. Bright, punchy, rosy skin tones",
                  grain=0.02, grain_size=0.0012, sharpness=0.32, bend=0.010, fringe=0.004, edges=0.24, contrast=1.22,
                  saturation=1.26, tint=(1.26, 1.09, 1.06), grain_color=0.5),
    "HASSELBLAD": _cam("Hasselblad X2D II", (43.8, 32.9), 4 / 3, 80.0, 5.6, 100, 125,
                       "Medium format photo camera, 4:3. Very clean and detailed, light and natural",
                       grain=0.008, grain_size=0.0010, sharpness=0.50, edges=0.02, contrast=1.10, saturation=1.14,
                       tint=(1.115, 1.10, 1.075)),
    "IPHONE": _cam("iPhone 17 Pro", (9.84, 7.38), 4 / 3, 6.8, 1.78, 80, 120,
                   "Main phone camera, 4:3. Over-sharpened, bright shadows, strong colour",
                   grain=0.02, grain_size=0.0016, sharpness=0.75, bend=0.008, edges=0.04, contrast=0.98, saturation=1.20,
                   fade=0.04, grain_color=0.6),
    "GOPRO": _cam("GoPro Hero13", (6.27, 5.52), 16 / 9, 2.79, 2.5, 100, 240,
                  "Wide action camera, 16:9. Strong lens bend, everything sharp",
                  grain=0.07, grain_size=0.0018, sharpness=0.80, bend=0.22, fringe=0.012, edges=0.20, contrast=1.16,
                  saturation=1.26, tint=(0.985, 1.0, 1.02), grain_color=0.6),
    "MAVIC": _cam("DJI Mavic 4 Pro", (17.3, 13.0), 16 / 9, 14.0, 4.0, 100, 0,
                  "Drone camera, 28 mm equivalent, 16:9. Crisp, blue and colourful",
                  grain=0.03, grain_size=0.0014, sharpness=0.60, bend=0.010, fringe=0.003, edges=0.12, contrast=1.16,
                  saturation=1.28, tint=(0.945, 1.0, 1.075), grain_color=0.5),
    "FILM16": _cam("16 mm film", (12.42, 7.44), 12.42 / 7.44, 16.0, 2.8, 500, 0,
                   "Super 16 film. Clear grain, soft detail, warm",
                   grain=0.24, grain_size=0.0030, sharpness=-0.24, bend=0.010, fringe=0.007, edges=0.26, contrast=1.08,
                   saturation=0.96, tint=(1.05, 1.0, 0.92), fade=0.16, grain_color=0.35),
    "SUPER8": _cam("Super 8", (5.79, 4.01), 5.79 / 4.01, 12.0, 2.0, 200, 0,
                   "Home movie film. Heavy grain, very soft, faded and warm",
                   grain=0.42, grain_size=0.0048, sharpness=-0.52, bend=0.030, fringe=0.016, edges=0.48, contrast=1.14,
                   saturation=0.88, tint=(1.12, 1.0, 0.80), fade=0.32, grain_color=0.4),
    "VHS": _cam("VHS camcorder", (3.6, 2.7), 4 / 3, 3.9, 1.6, 400, 60,
                "Tape camcorder, 4:3. Blurry, smeared colour, uneven lines, low contrast",
                grain=0.20, grain_size=0.0042, sharpness=-0.62, bend=0.030, fringe=0.010, edges=0.16, contrast=0.90,
                saturation=1.30, tint=(1.03, 0.985, 1.05), fade=0.36, smear=1.0, tape=0.60, grain_color=0.8),
    "DIGICAM": _cam("2000s digicam", (5.76, 4.29), 4 / 3, 5.8, 2.8, 100, 60,
                    "Pocket camera from about 2005, 4:3. Harsh, noisy, cool",
                    grain=0.27, grain_size=0.0030, sharpness=0.74, bend=0.045, fringe=0.020, edges=0.28, contrast=1.38,
                    saturation=1.22, tint=(0.955, 1.0, 1.075), smear=0.24, grain_color=0.8),
    "SECURITY": _cam("Security camera", (5.57, 3.13), 16 / 9, 2.8, 1.6, 1600, 30,
                     "Fixed wide camera, 16:9. Greenish, washed out, noisy",
                     grain=0.28, grain_size=0.0034, sharpness=-0.30, bend=0.16, fringe=0.010, edges=0.34, contrast=0.96,
                     saturation=0.34, tint=(0.95, 1.05, 0.97), fade=0.26, smear=0.30, grain_color=0.5),
}
ITEMS = [(k, c["name"], c["tip"], i) for i, (k, c) in enumerate(CAMERAS.items())]
