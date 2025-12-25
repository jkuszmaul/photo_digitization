#!/usr/bin/env python3

# Requires python3-pil
# Requires exiftool

from PIL import Image, ExifTags

import io
import subprocess
import re
import os
import urllib
import json
from datetime import datetime

from pathlib import Path

import argparse
import asyncio
from http import HTTPStatus
import websockets
import jinja2

FILE = "file"
ORIGINAL_ANNOTATION = "original_annotation"
PEOPLE = "people"
DATE = "date"
GUESS_DATE = "guess_date"
NOTES = "notes"

SET_EXIF_DATA_ON_START = False

def guess_date_from_string(note):
  try:
    date_string = re.compile('[0-9]{1,2}/[0-9][0-9][0-9][0-9]').search(note)[0]
    return datetime.strptime(date_string, "%m/%Y")
  except (IndexError, TypeError) as e:
    # No such string; carry on.
    pass

  try:
    date_string = re.compile('[0-9]{1,2}/[0-9][0-9]').search(note)[0]
    return datetime.strptime(date_string, "%m/%y")
  except (IndexError, TypeError) as e:
    # No such string; carry on.
    pass

  try:
    date_string = re.compile('[0-9][0-9][0-9][0-9]').search(note)[0]
    return datetime.strptime(date_string, "%Y")
  except (IndexError, TypeError) as e:
    # No such string; carry on.
    pass
  return None

def set_exif_data(image: Path):
    json_file = image.with_suffix(".json")
    with open(json_file) as f:
      contents = json.load(f)
    date_arg = ["-AllDates=\"" + datetime.fromisoformat(contents[DATE]).strftime("%Y:%m:%d %H:%M:%S") + "\""] if contents[DATE] else []
    subprocess.run(["exiftool", "-overwrite_original", f"-iptc:Caption-Abstract=\"Original Notes: {contents[ORIGINAL_ANNOTATION]}\nAdditional Notes: {contents[NOTES]}\""] + date_arg + [str(image)], check=True)
      #exif[ExifTags.Base.DateTime] = contents[DATE]


def make_json_if_needed(root: Path):
  for current_dir_str, _, files in os.walk(root):
    current_dir = Path(current_dir_str)
    if "NOTES" in files:
      with open(current_dir / "NOTES") as f:
        notes = [line.strip() for line in f.readlines()]
    else:
      notes = []
    images = sorted(Path(current_dir / f) for f in files if f.endswith(".jpg"))
    for index, image_file in enumerate(images):
      json_file = image_file.with_suffix(".json")
      if not os.path.exists(json_file):
        note = "" if index >= len(notes) else notes[index]
        if not note:
          print(f"Missing note for {image_file}")
        with open(json_file, "w") as f:
          json.dump({FILE: str(image_file), ORIGINAL_ANNOTATION: note, PEOPLE: [], DATE: "", NOTES: ""}, f)

      # Do any repair we should do on existing files.
      with open(json_file) as f:
        file = f.read()
        print(json_file)
        print(file)
        contents = json.loads(file)
        guess_date = guess_date_from_string(contents[ORIGINAL_ANNOTATION])
        contents[GUESS_DATE] = guess_date.isoformat() if guess_date is not None else None
      with open(json_file, "w") as f:
        json.dump(contents, f)
      if SET_EXIF_DATA_ON_START:
        set_exif_data(image_file)

def get_all_images_data(root: Path):
  result = []
  for current_dir_str, _, files in os.walk(root):
    current_dir = Path(current_dir_str)
    images = [Path(current_dir / f) for f in files if f.endswith(".json")]
    for image in images:
      with open(image) as f:
        contents = f.read()
        result.append(json.loads(contents))
  return result


def render_index(root, subfolder):
  loader = jinja2.FileSystemLoader(searchpath=root)
  environment = jinja2.Environment(loader=loader)
  template = environment.get_template("index.html")
  return template.render({"images": get_all_images_data(root / subfolder)})

def process_request(root: Path, subfolder: Path, path, request_headers):
  path = urllib.parse.unquote(urllib.parse.urlparse(path)[2])
  if path == "/":
    return (HTTPStatus.OK, [("Content-Type", "HTML")], render_index(root, subfolder).encode("utf-8"))
  elif path == "/ws":
    return None
  elif path.endswith(".jpg"):
    # Strip leading /
    full_path = root / path[1:]
    print(f"Request for {path} at {root/path}")
    if os.path.exists(full_path):
      print(f"Found path!")
      with Image.open(full_path) as im:
        im.thumbnail((256, 256))
        out = io.BytesIO()
        im.save(out, format="JPEG")
        return (HTTPStatus.OK, [("Content-Type", "image/jpg")], out.getvalue())
    else:
      return (HTTPStatus.NOT_FOUND, [], "")
  else:
    return (HTTPStatus.NOT_FOUND, [], "")

def rotate_image(image: Path):
  print(image)
  with Image.open(image) as im:
    with open(image) as f:
      im.transpose(method=Image.Transpose.ROTATE_270).save(image)

def use_guess_date(image: Path):
  print(image)
  json_path = image.with_suffix(".json")
  with open(json_path) as f:
    contents = json.load(f)
  contents[DATE] = contents[GUESS_DATE]
  with open(json_path, "w") as f:
    json.dump(contents, f)
  set_exif_data(image)
  return [{"image": str(image), "date": contents[DATE]}]

def set_date(image: Path, date_str: str):
  print(image)
  json_path = image.with_suffix(".json")
  with open(json_path) as f:
    contents = json.load(f)
  try:
    parsed_date = datetime.fromisoformat(date_str)
  except ValueError as e:
    print(f"Invalid date {date_str}")
    return [{"image": str(image), "date": contents[DATE]}]
  contents[DATE] = date_str
  with open(json_path, "w") as f:
    json.dump(contents, f)
  set_exif_data(image)
  return [{"image": str(image), "date": contents[DATE]}]

async def handle(websocket, path):
    async for message in websocket:
      result = {}
      try:
        parsed = json.loads(message)
        action = parsed["action"]
        image_path = Path(parsed["image"])
        if action == "rotate":
          rotate_image(image_path)
          result["updated_images"] = [parsed["image"]]
        elif action == "use_guess_date":
          result["updated_dates"] = use_guess_date(image_path)
        elif action == "set_date":
          result["updated_dates"] = set_date(image_path, parsed["date"])
      except json.JSONDecodeError:
        print(f"Unable to parse {message}")
      await websocket.send(json.dumps(result))

def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("path", type=Path)
  parser.add_argument("--port", default=8000, type=int)
  parser.add_argument("--subfolder", default=Path("."), type=Path)
  args = parser.parse_args()
  make_json_if_needed(args.path)

  asyncio.get_event_loop().run_until_complete(
      websockets.serve(handle, '0.0.0.0', args.port, process_request=lambda path, headers : process_request(args.path, args.subfolder, path, headers)))
  asyncio.get_event_loop().run_forever()

if __name__ == "__main__":
  main()
