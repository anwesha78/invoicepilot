// Draws an illustrative (fictional) invoice on a canvas and reports where the headline fields sit (normalised 0..1),
// so the hero can lift exactly those regions off the page. Same drawing feeds the 3D texture and the static fallback.
export const SHEET_W = 1024
export const SHEET_H = 1448

export const FIELDS = [
  { key: 'vendor', label: 'Vendor', value: 'Aravalli Electronics', side: 'left' },
  { key: 'invoice', label: 'Invoice no.', value: 'AEI-1259', side: 'right' },
  { key: 'po', label: 'PO', value: 'PO-90003', side: 'left' },
  { key: 'total', label: 'Total', value: '₹ 2,02,734.62', side: 'right' },
]

const INK = '#1E1C19', MUTE = '#8A8276', RULE = '#D9D0C0'

export async function drawSampleInvoice() {
  try { await Promise.all(['600 40px "Fraunces Variable"', '400 20px "Inter Variable"', '400 20px "JetBrains Mono"'].map((f) => document.fonts.load(f))) } catch { /* fallback fonts */ }
  const c = document.createElement('canvas')
  c.width = SHEET_W; c.height = SHEET_H
  const g = c.getContext('2d')
  const rects = {}
  const box = (k, x, y, w, h) => { rects[k] = [x / SHEET_W, y / SHEET_H, (x + w) / SHEET_W, (y + h) / SHEET_H] }
  g.fillStyle = '#FFFFFF'; g.fillRect(0, 0, SHEET_W, SHEET_H)
  const M = 84
  // letterhead
  g.fillStyle = INK; g.font = '600 46px "Fraunces Variable", Georgia, serif'; g.textBaseline = 'top'
  g.fillText('Aravalli Electronics', M, 92); box('vendor', M - 10, 84, 470, 64)
  g.font = '400 19px "Inter Variable", system-ui'; g.fillStyle = MUTE
  g.fillText('Industries Pvt Ltd · Plot 7, Sector 37, Gurugram 122001', M, 150)
  g.fillText('GSTIN 06AAACA1234B1Z5 · accounts@aravalli-electronics.in', M, 176)
  g.fillStyle = INK; g.font = '600 22px "Inter Variable", system-ui'; g.textAlign = 'right'
  g.fillText('TAX INVOICE', SHEET_W - M, 96); g.textAlign = 'left'
  g.fillStyle = INK; g.fillRect(M, 222, SHEET_W - 2 * M, 2)
  // meta
  const meta = [['Invoice no.', 'AEI-1259', 'invoice'], ['Date', '18 Dec 2026', null], ['PO number', 'PO-90003', 'po'], ['Terms', '2/10 Net 30', null]]
  meta.forEach(([k, v, key], i) => {
    const x = i % 2 ? 560 : M, y = 256 + Math.floor(i / 2) * 58
    g.font = '400 17px "Inter Variable"'; g.fillStyle = MUTE; g.fillText(k, x, y)
    g.font = '400 23px "JetBrains Mono", monospace'; g.fillStyle = INK; g.fillText(v, x, y + 22)
    if (key) box(key, x - 10, y - 6, 260, 58)
  })
  g.font = '400 17px "Inter Variable"'; g.fillStyle = MUTE; g.fillText('Bill to', M, 396)
  g.font = '400 20px "Inter Variable"'; g.fillStyle = INK
  g.fillText('Aurora Precision Manufacturing Pvt Ltd', M, 420); g.fillStyle = MUTE; g.fillText('KIADB Industrial Area, Doddaballapur, Karnataka', M, 446)
  // table
  let y = 510
  g.fillStyle = INK; g.fillRect(M, y, SHEET_W - 2 * M, 2)
  g.font = '600 15px "Inter Variable"'; g.fillStyle = MUTE
  const cols = [M, M + 70, 600, 720, SHEET_W - M]
  ;['#', 'Description', 'Qty', 'Rate', 'Amount'].forEach((h, i) => { g.textAlign = i >= 2 ? 'right' : 'left'; g.fillText(h.toUpperCase(), i >= 2 ? cols[i] + (i === 4 ? 0 : 60) : cols[i], y + 16) })
  y += 50
  const lines = [['Servo motor controller SMC-40', '12', '7,450.00', '89,400.00'], ['Encoder cable assembly, 5 m', '24', '1,180.00', '28,320.00'],
    ['Panel-mount HMI 7"', '3', '14,600.00', '43,800.00'], ['Installation & commissioning', '1', '10,290.00', '10,290.00']]
  g.font = '400 19px "Inter Variable"'
  lines.forEach(([d, q, r, a], i) => {
    g.textAlign = 'left'; g.fillStyle = MUTE; g.fillText(String(i + 1), M, y); g.fillStyle = INK; g.fillText(d, M + 70, y)
    g.font = '400 19px "JetBrains Mono"'; g.textAlign = 'right'; g.fillText(q, 660, y); g.fillText(r, 780, y); g.fillText(a, SHEET_W - M, y); g.font = '400 19px "Inter Variable"'
    g.fillStyle = RULE; g.fillRect(M, y + 34, SHEET_W - 2 * M, 1); y += 52
  })
  // totals
  y += 18
  const tot = [['Taxable value', '1,71,810.00'], ['CGST 9%', '15,462.90'], ['SGST 9%', '15,462.90']]
  tot.forEach(([k, v]) => { g.textAlign = 'right'; g.fillStyle = MUTE; g.font = '400 18px "Inter Variable"'; g.fillText(k, 760, y); g.fillStyle = INK; g.font = '400 19px "JetBrains Mono"'; g.fillText(v, SHEET_W - M, y); y += 36 })
  g.fillStyle = INK; g.fillRect(560, y, SHEET_W - M - 560, 2); y += 16
  g.font = '600 21px "Inter Variable"'; g.fillText('Total (INR)', 760, y + 4); g.font = '600 30px "JetBrains Mono"'; g.fillText('2,02,734.62', SHEET_W - M, y)
  box('total', 560, y - 12, SHEET_W - M - 560 + 10, 58)
  g.textAlign = 'left'
  // words + bank
  y += 84
  g.font = 'italic 400 17px "Inter Variable"'; g.fillStyle = MUTE; g.fillText('Rupees two lakh two thousand seven hundred thirty-four and sixty-two paise only', M, y)
  y += 64
  g.fillStyle = INK; g.font = '600 17px "Inter Variable"'; g.fillText('Bank details', M, y)
  g.font = '400 18px "JetBrains Mono"'; g.fillStyle = INK
  g.fillText('HDFC Bank · A/c 50200012345678 · IFSC HDFC0001234', M, y + 28)
  // footer
  g.fillStyle = RULE; g.fillRect(M, SHEET_H - 150, SHEET_W - 2 * M, 1)
  g.font = '400 16px "Inter Variable"'; g.fillStyle = MUTE; g.fillText('For Aravalli Electronics Industries Pvt Ltd', M, SHEET_H - 126)
  g.textAlign = 'right'; g.fillText('Page 1 of 1', SHEET_W - M, SHEET_H - 126)
  return { canvas: c, rects, url: c.toDataURL('image/png') }
}
