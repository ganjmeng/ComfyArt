async ({ garment, baseline }) => {
  const decode = async (encoded) => {
    const bytes = Uint8Array.from(atob(encoded), character => character.charCodeAt(0));
    return createImageBitmap(new Blob([bytes], { type: 'image/png' }));
  };
  const source = await decode(garment);
  const original = await decode(baseline);
  const box = { x: 666, y: 503, width: 243, height: 151 };
  const crop = { x: 330, y: 278, width: 314, height: 181 };

  const canvas = document.createElement('canvas');
  canvas.width = box.width;
  canvas.height = box.height;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(source, crop.x, crop.y, crop.width, crop.height, 0, 0, box.width, box.height);
  const print = ctx.getImageData(0, 0, box.width, box.height);
  ctx.clearRect(0, 0, box.width, box.height);
  ctx.drawImage(original, box.x, box.y, box.width, box.height, 0, 0, box.width, box.height);
  const cloth = ctx.getImageData(0, 0, box.width, box.height);
  const layer = ctx.createImageData(box.width, box.height);
  const paidPrint = { x: 684, y: 519, width: 211, height: 112 };

  const coordinateAt = (points, y) => {
    const i = points.findIndex((point) => point[0] >= y);
    if (i < 1) return points[i < 0 ? points.length - 1 : 0][1];
    const [startY, startX] = points[i - 1];
    const [endY, endX] = points[i];
    return startX + (endX - startX) * (y - startY) / (endY - startY);
  };
  const leftChain = [[500, 755], [520, 760], [540, 766], [560, 770], [580, 774],
    [600, 779], [620, 782], [640, 787], [660, 790]];
  const rightChain = [[500, 834], [520, 831], [540, 827], [560, 823], [580, 819],
    [600, 815], [620, 811], [640, 806], [660, 801]];
  const clamp = (value) => Math.max(0, Math.min(1, value));
  const smooth = (value) => clamp(value) ** 2 * (3 - 2 * clamp(value));
  const sample = (data, x, y, channel) => data.data[4 * (y * box.width + x) + channel];

  for (let y = 0; y < box.height; y++) {
    const py = y + box.y;
    const row = y / (box.height - 1);
    const originalLeft = Math.round(3 + 3 * row);
    const originalRight = Math.round(box.width - 3 - 4 * row);
    const chainL = coordinateAt(leftChain, py);
    const chainR = coordinateAt(rightChain, py);
    for (let x = 0; x < box.width; x++) {
      const px = x + box.x;
      const offset = 4 * (y * box.width + x);
      const front = x / (box.width - 1);
      const margin = Math.min(
        x - originalLeft, originalRight - x, y - 3 - 4 * front, box.height - 3 - y + 3 * front,
      );
      const distance = Math.min(Math.abs(px - chainL), Math.abs(px - chainR));
      const alpha = smooth(margin / 7) * smooth((distance - 4) / 4);
      if (!alpha) continue;

      // Scale the sharper paid print to the target shape. The matching photographed
      // reference supplies the small spans occluded by the necklace in the paid source.
      const paidX = Math.round(paidPrint.x + (x - originalLeft) / (originalRight - originalLeft) * paidPrint.width);
      const paidY = Math.round(paidPrint.y + row * paidPrint.height);
      const sampleLeft = coordinateAt(leftChain, paidY);
      const sampleRight = coordinateAt(rightChain, paidY);
      const sampleDistance = Math.min(Math.abs(paidX - sampleLeft), Math.abs(paidX - sampleRight));
      const paidWeight = smooth((sampleDistance - 4) / 5) * 0.91;
      const lowBlue = (sample(cloth, 0, y, 2) + sample(cloth, box.width - 1, y, 2)) / 2;
      const illumination = (lowBlue - 150) * 0.10;
      for (let channel = 0; channel < 3; channel++) {
        const offsetByChannel = [1, 3, 6][channel];
        const garmentValue = print.data[offset + channel] * 0.97 + offsetByChannel + illumination;
        const paidValue = sample(cloth, paidX - box.x, paidY - box.y, channel);
        layer.data[offset + channel] = paidWeight * paidValue + (1 - paidWeight) * garmentValue;
      }
      layer.data[offset + 3] = Math.round(255 * alpha);
    }
  }
  ctx.putImageData(layer, 0, 0);
  return { png: canvas.toDataURL('image/png').split(',')[1], box, crop, leftChain, rightChain };
}
