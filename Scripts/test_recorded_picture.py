import unittest

from recorded_picture import FRAME_BYTES, WIDTH, measure

def frame(changes=(), background=80):
    image = bytearray([background]) * FRAME_BYTES
    for left,top,right,bottom,value in changes:
        for row in range(top,bottom):
            start = row*WIDTH + left
            image[start:start+right-left] = bytes([value])*(right-left)
    return image

class RecordedPictureTests(unittest.TestCase):
    def test_stationary_picture_and_corner_overlay(self):
        pixels=b"".join(frame([(0,0,9,7,t%2*180)], 80+t%3) for t in range(100))
        self.assertEqual(measure(pixels),{"samples":100,"changes":0,"moving_quarters":0})

    def test_single_cut_spanning_a_quarter_boundary(self):
        pixels=bytes(frame())*24 + bytes(frame(background=140))*76
        self.assertEqual(measure(pixels)["moving_quarters"],1)
        self.assertEqual(measure(pixels)["changes"],1)

    def test_slow_independent_changes_away_from_the_center(self):
        pixels=b"".join(frame([(12,10,35,16,50+(t%50)*2),(44,28,67,34,50+(t%50)*2)]) for t in range(100))
        scores=measure(pixels)
        self.assertEqual(scores["moving_quarters"],4)
        self.assertGreater(scores["changes"],8)

if __name__=="__main__":
    unittest.main()
