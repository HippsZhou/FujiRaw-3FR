"""Offline tests. No camera files required."""
import numpy as np
from rawbridge import gfoptics as g

r = np.array([0.,.4,.8,1.])
one = np.ones_like(r)
a = np.arange(320*480,dtype=np.uint16).reshape(320,480)%16000
black = [50,60,70,80]
assert np.array_equal(g.correct(a,black,g.make_maps(r,one,one,one,one)),a)
b = np.zeros_like(a)
for y,x in np.ndindex(2,2):
    b[y::2,x::2] = 200*(2*y+x+1)
out = g.correct(b,black,g.make_maps(r,1-r*r*.04,1+r*.001,1-r*.001,one))
assert np.max(abs(out-b))<.001
gain = g.correct(b,black,g.make_maps(r,one,one,one,1-.5*r*r))
assert abs(gain[0,0]-350)<.01
# A ramp on each phase has analytic values after radial displacement.
yy,xx = np.indices(a.shape)
ramp = (xx+yy+1000).astype(np.uint16)
maps = g.make_maps(r,one,one-.005*r*r,one-.009*r*r,one)
out = g.correct(ramp,black,maps)
cy,cx = (np.array(a.shape)-1)/2
rad2 = ((xx-cx)**2+(yy-cy)**2)/(cx*cx+cy*cy)
ca = np.where((yy%2==0)&(xx%2==0),.005,np.where((yy%2==1)&(xx%2==1),.009,0))
expected = ramp-ca*rad2*(xx-cx+yy-cy)
assert np.max(abs(out-expected)[4:-4,4:-4])<.002
print('OK')
