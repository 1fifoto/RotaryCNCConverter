#!/usr/bin/env python3

import argparse
import re
from pathlib import Path


GCODE_RE = re.compile(r'\bG0?([01])\b', re.IGNORECASE)

WORD_RE = re.compile(
  r'([XYZAF])\s*(-?(?:\d+(?:\.\d*)?|\.\d+))',
  re.IGNORECASE
)


def split_newline(line: str) -> tuple[str, str]:
  if line.endswith('\r\n'):
    return line[:-2], '\r\n'
  if line.endswith('\n'):
    return line[:-1], '\n'
  return line, ''


def parse_motion_line(line: str) -> dict | None:
  body, newline = split_newline(line)

  g_match = GCODE_RE.search(body)
  if g_match is None:
    return None

  suffix = body[g_match.end():]

  words: dict[str, str] = {}

  for match in WORD_RE.finditer(suffix):
    words[match.group(1).upper()] = match.group(2)

  if not any(axis in words for axis in ('X', 'Y', 'Z', 'A')):
    return None

  return {
    'newline': newline,
    'g_code': f'G0{g_match.group(1)}',
    'words': words,
  }


def get_output_a(words: dict[str, str]) -> float | None:
  if 'A' in words:
    return float(words['A'])
  if 'Y' in words:
    return float(words['Y'])
  return None


def is_near(value: float, target: float, tolerance: float) -> bool:
  return abs(value - target) <= tolerance


def get_full_rotation_delta(
  previous_a: float | None,
  current_a: float | None,
  tolerance: float,
) -> float | None:
  if previous_a is None or current_a is None:
    return None

  if is_near(previous_a, 0.0, tolerance) and is_near(current_a, 360.0, tolerance):
    return 360.0

  if is_near(previous_a, 360.0, tolerance) and is_near(current_a, 0.0, tolerance):
    return -360.0

  if is_near(previous_a, -180.0, tolerance) and is_near(current_a, 180.0, tolerance):
    return 360.0

  if is_near(previous_a, 180.0, tolerance) and is_near(current_a, -180.0, tolerance):
    return -360.0

  return None


def format_absolute_motion(parsed: dict) -> str:
  words = parsed['words']
  output_words: list[str] = []

  if 'X' in words:
    output_words.append(f'X{words["X"]}')

  if 'Z' in words:
    output_words.append(f'Z{words["Z"]}')

  output_a = get_output_a(words)
  if output_a is not None:
    output_words.append(f'A{output_a:.3f}')

  if 'F' in words:
    output_words.append(f'F{words["F"]}')

  return parsed['g_code'] + ' ' + ' '.join(output_words) + parsed['newline']


def format_incremental_half_move(
  g_code: str,
  delta_x: float,
  delta_z: float,
  delta_a: float,
  feed: str | None,
  newline: str,
) -> str:
  output_words = [
    f'X{delta_x:.3f}',
    f'Z{delta_z:.3f}',
    f'A{delta_a:.3f}',
  ]

  if feed is not None:
    output_words.append(f'F{feed}')

  return g_code + ' ' + ' '.join(output_words) + newline


def convert_file(base_filename: str, seam_tolerance_degrees: float) -> Path:
  input_path = Path(base_filename).with_suffix('.NC')
  output_path = Path(base_filename).with_suffix('.mmg')

  if not input_path.exists():
    raise FileNotFoundError(f'Input file not found: {input_path}')

  with input_path.open('r', encoding='utf-8', newline='') as input_file:
    lines = input_file.readlines()

  converted_lines: list[str] = []

  previous_x: float | None = None
  previous_z: float | None = None
  previous_a: float | None = None

  for line in lines:
    parsed = parse_motion_line(line)

    if parsed is None:
      converted_lines.append(line)
      continue

    words = parsed['words']

    current_x = float(words['X']) if 'X' in words else previous_x
    current_z = float(words['Z']) if 'Z' in words else previous_z
    current_a = get_output_a(words)

    full_rotation_delta = get_full_rotation_delta(
      previous_a,
      current_a,
      seam_tolerance_degrees,
    )

    if (
      full_rotation_delta is not None
      and previous_x is not None
      and previous_z is not None
      and current_x is not None
      and current_z is not None
    ):
      half_delta_x = (current_x - previous_x) / 2.0
      half_delta_z = (current_z - previous_z) / 2.0
      half_delta_a = full_rotation_delta / 2.0
      feed = words.get('F')

      converted_lines.append('G91' + parsed['newline'])
      converted_lines.append(
        format_incremental_half_move(
          parsed['g_code'],
          half_delta_x,
          half_delta_z,
          half_delta_a,
          feed,
          parsed['newline'],
        )
      )
      converted_lines.append(
        format_incremental_half_move(
          parsed['g_code'],
          half_delta_x,
          half_delta_z,
          half_delta_a,
          feed,
          parsed['newline'],
        )
      )
      converted_lines.append('G90' + parsed['newline'])
    else:
      converted_lines.append(format_absolute_motion(parsed))

    if current_x is not None:
      previous_x = current_x

    if current_z is not None:
      previous_z = current_z

    if current_a is not None:
      previous_a = current_a

  with output_path.open('w', encoding='utf-8', newline='') as output_file:
    output_file.writelines(converted_lines)

  return output_path


def parse_args() -> argparse.Namespace:
  parser = argparse.ArgumentParser(
    description=(
      'Convert Laguna CNC Turner .NC output to Asmbly rotary .mmg output. '
      'Y is converted to A. Output order is X Z A F.'
    )
  )

  parser.add_argument(
    'filename',
    help='Input filename without extension. Reads .NC and writes .mmg.',
  )

  parser.add_argument(
    '--seam-tolerance',
    type=float,
    default=0.5,
    help=(
      'Degrees used to detect full-rotation seam crossings. '
      'Detects 0<->360, -180->180, and 180->-180. Default: 0.5.'
    ),
  )

  return parser.parse_args()


def main() -> int:
  args = parse_args()

  if args.seam_tolerance < 0 or args.seam_tolerance >= 180:
    print('ERROR: --seam-tolerance must be >= 0 and < 180')
    return 2

  try:
    output_path = convert_file(args.filename, args.seam_tolerance)
  except Exception as exc:
    print(f'ERROR: {exc}')
    return 1

  print(f'Wrote: {output_path}')
  return 0


if __name__ == '__main__':
  raise SystemExit(main())