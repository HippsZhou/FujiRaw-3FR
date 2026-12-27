"""Offline regression tests for the Fuji 50/100 MP split."""
import tempfile,json,struct
from pathlib import Path
from unittest.mock import Mock,patch
import numpy as np
from rawbridge import fujiraw as app,x2dii as x
from tools.calibrate100 import chroma_fit
from rawbridge.calibration20 import prepare

def test_fit():
    data=np.loadtxt(Path(__file__).resolve().parents[1] / 'assets' / 'paired100.csv',delimiter=',',skiprows=1)
    a,b=data[:,1:4],data[:,4:7]
    ids=np.arange(18)
    assert np.allclose(chroma_fit(a,b,ids),x.RESPONSE,atol=1e-9)
    inp,expected,_,wb,ratio=prepare(a,b)
    pred=np.stack([chroma_fit(a,b,ids[ids!=i])@a[i] for i in ids])*wb
    def err(v):
        r=v[:18]/expected[:18]
        return float(abs(r[:,[0,2]]/r[:,1:2]-1).mean()*100)
    assert abs(err(pred)-x.CONF['loo_ratio_mape'])<.001
    assert err(pred)<err(inp)
    print('Neutral and LOO R/G, B/G MAPE',err(inp),err(pred))

def test_header(folder):
    for lens in [None,('XCD 38V',38,38,38,2.5),('XCD 35-75',64,35,75,3.5)]:
        h=x.metadata({37380:-.7,33437:5.6,34855:100,33434:1/40,36867:'2025:05:16 15:12:13'},lens,[3.,1.,1.5],6)
        assert h[1590:24694]==x.HEAD[1590:24694]
        assert struct.unpack_from('<ii',h,1504)==(-7,10)
        p=folder/'test.bin'
        p.write_bytes(h)
        app.verify_lens(p,lens,x.OFFSET)

def test_sony():
    from rawbridge.sony_input import FACTOR, lens_maps, BUILTIN
    assert FACTOR==2**.75 and lens_maps([(),(),()]) is None
    assert np.isfinite(BUILTIN).all() and np.linalg.cond(BUILTIN)<10
    for lens in ('','FE 20-70mm F4 G'):
        h=x.metadata({37380:-1.3,37386:37},lens,[2.,1.,1.6],0,sony=True)
        assert h[1590:24694]==x.HEAD[1590:24694]
        assert struct.unpack_from('<ii',h,1504)==(-13,10)
        assert struct.unpack_from('<HH',h,1110)==(1204,1250)
        assert struct.unpack_from('<HH',h,1122)==(9504,6336)
        count=struct.unpack_from('<H',h,1202)[0]
        tags={tag for tag,_,_,_ in struct.iter_unpack('<HHII',h[1204:1204+count*12])}
        assert (42036 in tags)==bool(lens)
        assert not ({42034,42035}&tags)
    print('PASS Sony metadata, crop, exposure')

def test_batch(folder):
    w=app.Window.__new__(app.Window)
    w.busy=False
    w.large_only=False
    w.files={}
    w.mode=Mock()
    w.mode.current.side_effect=lambda i=None: setattr(w,'idx',i) if i is not None else w.idx
    w.mode_title=Mock()
    w.sony_note=Mock()
    w.body=Mock()
    w.small_mode=0
    w.mode_pending=True
    w.table=Mock()
    w.table.get_children.return_value=[]
    w.table.insert.side_effect=lambda *args,**kw:kw['values'][0]
    w.folder=Mock()
    w.custom_folder=False
    w.progress={}
    w.status=Mock()
    w.issue_button=Mock()
    w.status_label=Mock()
    paths=[]
    for model in ['GFX 50R','GFX 50S','GFX50S II','GFX 100','GFX100S','GFX100 II','GFX100S II','GFX100RF','GFX100X']:
        p=folder/(model+'.RAF')
        p.write_bytes(b'FUJIFILMCCD-RAW'.ljust(28,b' ')+model.encode().ljust(32,b'\0'))
        paths.append(p)
    def pending():
        assert w.mode_pending and not w.files
        w.mode_title.config.assert_called_with(text="处理模式  ")
        w.mode.config.assert_called_with(values=("待定",),state="disabled")
        assert w.idx==0
    w.update_modes(())
    pending()
    w.import_files(paths[-1:])
    pending()
    w.import_files(paths[:1])
    assert w.idx==0 and not w.mode_pending
    w.mode.config.assert_called_with(values=tuple(app.UI_MODES.values()),state="readonly")
    w.mode.current(1)
    w.reset()
    pending()
    w.import_files(paths[3:])
    w.mode.config.assert_called_with(values=("X2D II（自动）",),state="disabled")
    assert len(w.files)==5 and w.large_only and w.idx==0
    w.import_files(paths)
    assert len(w.files)==8 and not w.large_only and w.idx==1
    with patch.object(x,'convert',return_value=None) as mock,patch.object(app,'source_exif',return_value={}):
        for p in paths[3:-1]:app.convert(p,folder,'classicii',optics=True)
        assert mock.call_count==5 and mock.call_args.args[4][0]=='XCD 38V'
        assert mock.call_args_list[0].args[4] is None
    w.import_files(paths[:3])
    assert len(w.files)==3 and w.idx==1
    previous=dict(w.files)
    done=folder/'output.3FR'
    done.touch()
    w.import_files((done,))
    assert w.files==previous and "Phocus" in w.issues[0][1]
    w.import_files((folder/'missing.RAF',))
    assert w.files==previous and "不存在" in w.issues[0][1]
    w.import_files([folder])
    assert len(w.files)==8 and len(w.issues)==1 and "GFX100X" in w.issues[0][1]
    sub=folder/'含 空格'
    sub.mkdir()
    w.import_files([sub])
    assert len(w.files)==8 and "本层" in w.issues[0][1]
    p=sub/'示例.RaF'
    p.write_bytes(b'FUJIFILMCCD-RAW'.ljust(28,b' ')+b'GFX-100S_II'.ljust(32,b'\0'))
    w.import_files((sub,p,done))
    assert list(w.files.values())==[p] and w.large_only and len(w.issues)==2
    w.import_files(str(p))
    assert len(w.files)==1 and not w.issues
    w.reset()
    pending()
    w.import_files(paths[:1])
    assert w.idx==1
    sony_paths=[folder/'A7CR.ArW',folder/'A7R V.ARW']
    for item in sony_paths:item.touch()
    with patch.object(app.sony_input,'check_arw',side_effect=lambda p:p.stem):
        w.import_files(sony_paths)
        assert w.large_only and len(w.files)==2 and not w.mode_pending
        w.mode.config.assert_called_with(values=("X2D II（自动）",),state="disabled")
        assert w.sony_note.pack.called
        w.import_files(sony_paths+paths[3:8])
        assert w.large_only and len(w.files)==7
        w.import_files([folder])
        assert not w.large_only and len(w.files)==10 and w.idx==1
        with patch.object(x,'convert') as conv:
            for src in sony_paths:app.convert(src,folder,"classicii",optics=True)
            assert conv.call_count==2 and conv.call_args.kwargs['sony']
        w.reset()
        pending()
    broken=folder/'broken.ARW'
    broken.write_bytes(b'not a TIFF')
    w.import_files([broken])
    pending()
    assert len(w.issues)==1
    print('PASS Sony, mixed folder, empty & damaged input')
    print("PASS empty, invalid, reset, 50, 100 and restored 50 mode")
    print('PASS header detection, mode selection, mixed imports, lens metadata')
if __name__=='__main__':
    test_fit()
    test_sony()
    with tempfile.TemporaryDirectory() as tmp:
        test_header(Path(tmp))
        test_batch(Path(tmp))
