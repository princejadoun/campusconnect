"""
QR Code generation utilities for CampusConnect.
Generates in-memory PNG QR code images using `qrcode` and `io.BytesIO`.
Owned by Member 3 (QR Attendance Module).
"""

import io
import qrcode
from qrcode.constants import ERROR_CORRECT_M


def generate_qr_code(token: str, box_size: int = 10, border: int = 4) -> io.BytesIO:
    """
    Generates a QR code image as an in-memory PNG byte stream from the given registration token.

    By using io.BytesIO, the image is created and streamed directly in RAM without saving
    temporary files to the filesystem, ensuring high performance, security, and scalability.

    :param token: The unique Registration.qr_token string to encode.
    :param box_size: The pixel size of each box/module in the QR grid (default 10).
    :param border: The thickness of the quiet zone border in boxes (default 4).
    :return: Seeked io.BytesIO stream containing the PNG image data.
    :raises ValueError: If token is empty or None.
    """
    if not token or not str(token).strip():
        raise ValueError("QR token must be a non-empty string.")

    # Initialize the QR code generator with medium error correction (tolerates up to ~15% damage)
    qr = qrcode.QRCode(
        version=1,
        error_correction=ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )

    # Encode the token data inside the matrix
    qr.add_data(str(token).strip())
    qr.make(fit=True)

    # Render as an RGB/grayscale PIL image with black modules on white background
    img = qr.make_image(fill_color="black", back_color="white")

    # Buffer the image directly into memory as PNG
    stream = io.BytesIO()
    img.save(stream, format="PNG")
    stream.seek(0)

    return stream
