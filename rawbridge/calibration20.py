from pathlib import Path
from . import ASSETS
import numpy as np
import csv

def neutral(x):
    # Four middle gray patches anchor neutral, avoiding clipping and black.
    return 1/np.median(x[19:23]/x[19:23,1:2],axis=0)

def prepare(fuji,x1d):
    f,h=neutral(fuji),neutral(x1d)
    x=fuji*f
    y=x1d*h
    ratio=np.median(y[19:23,1]/x[19:23,1])
    return x,y/ratio,f,h,ratio

def fit(fuji,x1d,ids):
    x,y,f,h,ratio=prepare(fuji,x1d)
    x,y=x[ids],y[ids]
    # Neutral-preserving two-axis basis. Row vectors in this fit; exported
    # response applies to camera RGB column vectors before white balance.
    basis=np.array([[1.,0],[-1, -1],[0,1]])
    m=np.eye(3)
    for i in range(3):
        div=np.sqrt(np.maximum(y[:,i],0.15*y.mean(1))*x.mean(1))[:,None]
        A=(x@basis)/div
        b=(y-x)[:,i:i+1]/div
        m[:,i]+=basis@np.linalg.solve(A.T@A+0.15*np.eye(2),A.T@b[:,0])
    return (np.diag(f)@m@np.diag(1/h)).T

def read_data():
    data=np.loadtxt(ASSETS / "paired20.csv",delimiter=",",skiprows=1)
    assert data.shape==(24,7)
    return data[:,1:4],data[:,4:7]

def validate(fuji,x1d):
    idx=np.arange(18)
    x,y,f,h,ratio=prepare(fuji,x1d)
    test=np.stack([fit(fuji,x1d,idx[idx!=i])@fuji[i] for i in idx])*h
    return x[:18],test,y[:18]

if __name__=='__main__':
    from .classic20 import RESPONSE
    fuji,x1d=read_data()
    matrix=fit(fuji,x1d,np.arange(18))
    print('Expected response matrix',matrix)
    assert np.allclose(matrix,RESPONSE,rtol=0,atol=1e-9)
    direct,test,target=validate(fuji,x1d)
    print('Neutral-only / held-out corrected channel MAPE (%)',
          [np.mean(np.abs(v/target-1))*100 for v in [direct,test]])
