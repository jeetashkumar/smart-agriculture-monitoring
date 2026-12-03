
import base64
import re
from pathlib import Path


def decode_base64_to_image(input_file, output_dir):
    input_file = Path(input_file)
    output_dir = Path(output_dir)

    # Create output directory if it doesn't exist
    output_dir.mkdir(parents=True, exist_ok=True)

    # Read Base64 text
    base64_data = input_file.read_text(encoding="utf-8").strip()

    # Remove optional Data URI prefix
    if base64_data.startswith("data:image/"):
        base64_data = base64_data.split(",", 1)[1]

    # Remove whitespace and newlines
    base64_data = re.sub(r"\s+", "", base64_data)

    # Decode Base64
    try:
        image_bytes = base64.b64decode(
            base64_data,
            validate=True
        )
    except Exception as error:
        raise ValueError(f"Base64 decoding failed: {error}")

    if not image_bytes:
        raise ValueError("Decoded image is empty")

    # Detect image format using file signature
    if image_bytes.startswith(b"\xff\xd8\xff"):
        extension = ".jpg"
    elif image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        extension = ".png"
    elif image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP":
        extension = ".webp"
    else:
        raise ValueError("Decoded data is not a supported JPEG, PNG or WebP image")

    # Generate output filename
    output_file = output_dir / f"{input_file.stem}{extension}"

    # Save image
    output_file.write_bytes(image_bytes)

    print("\nImage decoded successfully!")
    print(f"Saved to: {output_file}")
    print(f"File size: {len(image_bytes):,} bytes")

    return output_file


if __name__ == "__main__":

    input_file = "image_base64.txt"
    output_dir = "captured_frames/decoded"

    decode_base64_to_image(
        input_file,
        output_dir
    )
