import cv2
import numpy as np

def analyse_rgb_image(input_path: str, output_path: str) -> dict:
    image = cv2.imread(input_path, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Input is not a readable image")

    bgr = image.astype(np.float32)
    b, g, r = cv2.split(bgr)
    eps = 1e-6

    # Excess Green and visible RGB indices. These are not NDVI.
    exg = 2.0 * g - r - b
    vari = (g - r) / (g + r - b + eps)
    gli = (2.0 * g - r - b) / (2.0 * g + r + b + eps)

    # Simple green-vegetation mask; thresholds need field-specific validation.
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    vegetation_mask = ((exg > 15) & (h >= 25) & (h <= 95) & (s > 35) & (v > 30))
    total_pixels = vegetation_mask.size
    vegetation_pct = float(vegetation_mask.sum() / total_pixels * 100.0)

    # Approximate yellow-pixel indicator, not a diagnosis.
    yellow_mask = (h >= 15) & (h <= 38) & (s > 45) & (v > 50)
    yellow_pct = float(yellow_mask.sum() / total_pixels * 100.0)

    # Annotate detected vegetation with a translucent green overlay.
    overlay = image.copy()
    green_layer = np.zeros_like(image)
    green_layer[:, :] = (0, 255, 0)
    mask_u8 = vegetation_mask.astype(np.uint8) * 255
    blended = cv2.addWeighted(image, 0.72, green_layer, 0.28, 0)
    overlay[vegetation_mask] = blended[vegetation_mask]
    cv2.imwrite(output_path, overlay)

    return {
        "vegetation_coverage_pct": round(vegetation_pct, 2),
        "exposed_soil_pct": round(max(0.0, 100.0 - vegetation_pct), 2),
        "exg_mean": round(float(np.mean(exg)), 4),
        "vari_mean": round(float(np.mean(vari)), 4),
        "gli_mean": round(float(np.mean(gli)), 4),
        "yellowing_pct": round(yellow_pct, 2),
        "weed_count": None,
        "notes": [
            "RGB-derived estimates only; not NDVI/NDRE.",
            "Yellowing percentage is a colour indicator, not a disease diagnosis.",
            "Exclude sky, trees and background with a field-of-view crop/mask before using as field-level statistics."
        ]
    }
