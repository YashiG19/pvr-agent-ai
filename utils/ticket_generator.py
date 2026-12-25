import base64
import hashlib
import html
from io import BytesIO
import os


def _render_qr_markup(payload):
    """Return an embedded QR code HTML snippet (real PNG via qrcode if installed, else deterministic SVG matrix)."""
    try:
        import qrcode

        qr = qrcode.QRCode(box_size=4, border=2)
        qr.add_data(payload)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#111827", back_color="#ffffff")
        buf = BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f'<img src="data:image/png;base64,{b64}" alt="Ticket QR" width="148" height="148" />'
    except Exception:
        # Pure-Python deterministic 21x21 QR-style SVG with finder patterns
        digest = hashlib.sha256(payload.encode("utf-8")).digest()
        size = 21
        cell = 6
        rects = []

        def in_finder(r, c):
            return (
                (r < 7 and c < 7)
                or (r < 7 and c >= size - 7)
                or (r >= size - 7 and c < 7)
            )

        def finder_on(r, c, ox, oy):
            lr, lc = r - ox, c - oy
            if lr in (0, 6) or lc in (0, 6):
                return True
            if 2 <= lr <= 4 and 2 <= lc <= 4:
                return True
            return False

        for r in range(size):
            for c in range(size):
                dark = False
                if r < 7 and c < 7:
                    dark = finder_on(r, c, 0, 0)
                elif r < 7 and c >= size - 7:
                    dark = finder_on(r, c, 0, size - 7)
                elif r >= size - 7 and c < 7:
                    dark = finder_on(r, c, size - 7, 0)
                elif not in_finder(r, c):
                    bit_idx = (r * size + c) % (len(digest) * 8)
                    dark = bool((digest[bit_idx // 8] >> (bit_idx % 8)) & 1)
                if dark:
                    rects.append(f'<rect x="{c * cell}" y="{r * cell}" width="{cell}" height="{cell}" fill="#111827" />')

        dim = size * cell
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{dim}" height="{dim}" '
            f'viewBox="0 0 {dim} {dim}" role="img" aria-label="Ticket QR">'
            f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
            + "".join(rects)
            + "</svg>"
        )


def generate_html_ticket(booking, payment=None, bill=None, output_dir="tickets"):
    """Generate a printable HTML e-ticket receipt with an embedded QR code."""
    os.makedirs(output_dir, exist_ok=True)
    booking_id = booking["booking_id"]
    payment = payment or {}
    bill = bill or {}

    qr_payload = (
        f"PVR|{booking_id}|{booking.get('show_id', '')}|"
        f"{booking.get('movie', '')}|{','.join(booking.get('seats', []))}|"
        f"{booking.get('amount', 0)}"
    )
    qr_markup = _render_qr_markup(qr_payload)

    seats_str = html.escape(", ".join(booking.get("seats", [])) or "N/A")
    food_str = html.escape(", ".join(booking.get("food", [])) or "None")
    offer_str = html.escape(booking.get("offer") or "None")
    status = html.escape(booking.get("status", "Confirmed"))
    badge_color = "#16a34a" if status.lower() == "confirmed" else "#dc2626"

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>PVR E-Ticket - {html.escape(booking_id)}</title>
  <style>
    body {{ font-family: Arial, sans-serif; background: #f3f4f6; margin: 0; padding: 24px; color: #111827; }}
    .ticket {{ max-width: 620px; margin: auto; background: #fff; border-radius: 12px; box-shadow: 0 6px 24px rgba(0,0,0,0.08); overflow: hidden; }}
    .header {{ background: #111827; color: #facc15; padding: 18px 24px; display: flex; justify-content: space-between; align-items: center; }}
    .badge {{ background: {badge_color}; color: #fff; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: bold; }}
    .body {{ padding: 24px; display: flex; gap: 24px; justify-content: space-between; }}
    .details {{ flex: 1; font-size: 14px; line-height: 1.7; }}
    .qr {{ text-align: center; font-size: 11px; color: #6b7280; }}
    .bill {{ border-top: 1px dashed #d1d5db; padding: 16px 24px; font-size: 14px; background: #f9fafb; }}
    .total {{ font-size: 18px; font-weight: bold; margin-top: 6px; }}
  </style>
</head>
<body>
  <div class="ticket">
    <div class="header">
      <div><strong>PVR CINEMAS</strong> — E-Ticket</div>
      <span class="badge">{status}</span>
    </div>
    <div class="body">
      <div class="details">
        <div><strong>Booking ID:</strong> {html.escape(booking_id)}</div>
        <div><strong>Payment ID:</strong> {html.escape(payment.get('payment_id', booking.get('payment_id', 'N/A')))}</div>
        <div><strong>Customer:</strong> {html.escape(booking.get('customer', ''))} ({html.escape(booking.get('city', ''))})</div>
        <div><strong>Movie:</strong> {html.escape(booking.get('movie', ''))}</div>
        <div><strong>Theatre:</strong> {html.escape(booking.get('theatre', ''))}</div>
        <div><strong>Screen:</strong> {html.escape(booking.get('screen', ''))}</div>
        <div><strong>Date &amp; Time:</strong> {html.escape(booking.get('date', ''))} | {html.escape(booking.get('time', ''))}</div>
        <div><strong>Seats:</strong> {seats_str}</div>
        <div><strong>Food:</strong> {food_str}</div>
        <div><strong>Offer:</strong> {offer_str}</div>
      </div>
      <div class="qr">
        {qr_markup}
        <div>{html.escape(booking_id)}</div>
      </div>
    </div>
    <div class="bill">
      <div>Ticket Total: ₹{float(bill.get('ticket_total', booking.get('amount', 0))):.2f}</div>
      <div>Food Total: ₹{float(bill.get('food_total', 0)):.2f}</div>
      <div>Discount: -₹{float(bill.get('discount', booking.get('discount', 0))):.2f}</div>
      <div class="total">Final Amount: ₹{float(booking.get('amount', 0)):.2f}</div>
    </div>
  </div>
</body>
</html>
"""
    file_path = os.path.join(output_dir, f"{booking_id}.html")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(doc)
    return os.path.abspath(file_path)
