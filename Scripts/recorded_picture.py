"""Observe motion inside the picture of an iPhone simulator recording."""
WIDTH, HEIGHT = 80, 44
FRAME_BYTES = WIDTH * HEIGHT
FILTER = "fps=2,crop=w='min(iw,ih*16/9)':h='min(ih,iw*9/16)',scale=80:44"
# The center and four interior panels exclude the device clock, player controls and picture edges.
REGIONS = ((16, 17, 64, 27), (11, 10, 38, 20), (42, 10, 69, 20),
           (11, 24, 38, 34), (42, 24, 69, 34))

def panel(frame, bounds):
    left, top, right, bottom = bounds
    return b"".join(frame[y*WIDTH+left:y*WIDTH+right] for y in range(top, bottom))

def changed(before, after):
    # Use the same 8-level luma difference and approximately 8 percent coverage as the screenshots.
    qualifying = sum(abs(a-b) >= 8 for a,b in zip(before,after))
    return qualifying * 256 >= len(before) * 20

def measure(pixels):
    if len(pixels) % FRAME_BYTES:
        raise ValueError("The simulator returned an incomplete frame")
    count = len(pixels) // FRAME_BYTES
    samples = [[panel(pixels[start:start+FRAME_BYTES], bounds) for bounds in REGIONS]
               for start in range(0, len(pixels), FRAME_BYTES)]
    changes = []
    prior = 0
    for index in range(1,count):
        # A slow pan may be imperceptible between adjacent half-second samples.
        # Compare up to four seconds apart, restarting the comparison after each change.
        reference = samples[max(prior,index-8)]
        regions = [changed(a,b) for a,b in zip(reference, samples[index])]
        if regions[0] or sum(regions[1:]) >= 2:
            changes.append(index)
            prior = index
    return {"samples":count, "changes":len(changes),
            "moving_quarters":len({min(3,4*index//count) for index in changes})}
