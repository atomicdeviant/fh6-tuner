import copy
import math

import pytest

from tuning_companion.studio import StudioStore, validate_project


def project():
    return {'schema':1,'name':'Stripe test','car':'1995 Chevrolet ZR1','width':512,'height':512,
            'layers':[{'id':'one','kind':'rectangle','name':'Stripe','x':256,'y':200,'width':300,'height':50,'rotation':30,'color':'#ff0000','opacity':0.5}]}


def test_save_reload_and_bounded_history(tmp_path):
    store=StudioStore(tmp_path/'studio.sqlite3')
    saved=store.save({'project':project()})
    for i in range(12):
        p=project();p['layers'][0]['x']=i
        saved=store.save({'id':saved['id'],'revision':saved['revision'],'project':p})
    reopened=StudioStore(store.path).get(saved['id'])
    assert reopened['revision']==13
    assert len(reopened['versions'])==10
    assert reopened['versions'][-1]['revision']==4
    assert reopened['project']['layers'][0]['x']==11


def test_conflict_preserves_latest_and_save_copy(tmp_path):
    store=StudioStore(tmp_path/'studio.sqlite3');p=project()
    first=store.save({'project':p});p['name']='Second edit'
    store.save({'id':first['id'],'revision':1,'project':p})
    with pytest.raises(ValueError,match='another window'):
        store.save({'id':first['id'],'revision':1,'project':project()})
    assert store.get(first['id'])['project']['name']=='Second edit'
    copy=store.save({'project':project()})
    assert copy['id']!=first['id'] and len(store.list())==2


@pytest.mark.parametrize('key,value',[('x',math.nan),('width',0),('opacity',2),('kind','script'),('color','url(https://example.com)'),('id','../escape')])
def test_invalid_geometry_rejected(key,value):
    p=project();p['layers'][0][key]=value
    with pytest.raises(ValueError):validate_project(p)


def test_duplicate_ids_rejected():
    p=project();p['layers'].append(copy.deepcopy(p['layers'][0]))
    with pytest.raises(ValueError):validate_project(p)


@pytest.mark.parametrize('font',['Arial','monospace','PP Mondwest','Impact','Georgia','Courier New','VT323'])
@pytest.mark.parametrize('italic',[None,False,True])
def test_text_and_artwork_persist_as_editable_objects(tmp_path,font,italic):
    p=project();p['layers'][0].update(kind='text',text='95',font=font,detail=96,
        source='data:image/png;base64,AAAA',tiles=[[0,0,0.5,1,'#ffffff',1]],flipX=True)
    if italic is not None:p['layers'][0]['italic']=italic
    store=StudioStore(tmp_path/'studio.sqlite3');saved=store.save({'project':p})
    assert store.get(saved['id'])['project']==p
    p['layers'][0].pop('italic',None)
    p['layers'][0]['kind']='artwork'
    assert validate_project(p)['layers'][0]['tiles']==p['layers'][0]['tiles']


def test_invalid_italic_flag_rejected():
    p=project();p['layers'][0]['italic']=True
    with pytest.raises(ValueError,match='italic'):validate_project(p)
    p['layers'][0].update(kind='text',italic='true')
    with pytest.raises(ValueError,match='italic'):validate_project(p)


@pytest.mark.parametrize('tile',[[0,0,2,1,'#ffffff',1],[0,0,.5,1,'bad',1],[0,0,.5,1,'#ffffff',float('nan')]])
def test_invalid_raster_tiles_rejected(tile):
    p=project();p['layers'][0].update(kind='artwork',detail=96,source='data:image/png;base64,AAAA',tiles=[tile])
    with pytest.raises(ValueError):validate_project(p)


def test_studio_http_auth_save_and_reload(tmp_path):
    from http.client import HTTPConnection
    import json
    import threading
    from tuning_companion.server import CompanionServer
    server = CompanionServer(0, 0, tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    def request(method, path, body=None, authorized=False):
        connection=HTTPConnection('127.0.0.1',server.server_port,timeout=3)
        headers={'Content-Type':'application/json'}
        if authorized: headers.update({'Origin':server.url,'X-Companion-Token':server.token})
        connection.request(method,path,None if body is None else json.dumps(body),headers)
        response=connection.getresponse();code=response.status;raw=response.read();connection.close()
        return code,raw
    try:
        assert request('GET','/studio')[0]==200
        assert request('POST','/api/studio/save',{'project':project()})[0]==403
        code,raw=request('POST','/api/studio/save',{'project':project()},True)
        assert code==200
        saved=json.loads(raw)
        code,raw=request('GET','/api/studio/projects/'+saved['id'])
        assert code==200 and json.loads(raw)['project']==project()
        assert len(json.loads(request('GET','/api/studio/projects')[1])['projects'])==1
        assert request('POST','/api/studio/save',{'id':saved['id'],'revision':0,'project':project()},True)[0]==400
    finally:
        server.shutdown();server.server_close();thread.join(3)


@pytest.mark.parametrize('width,height',[(180,120),(181,123)])
def test_browser_export_has_only_artwork_and_loads(tmp_path,width,height):
    import json
    from pathlib import Path
    import subprocess
    from fh6_typecode_import import load_shapes
    root=Path(__file__).resolve().parents[1]
    script=f"const M=require('./tuning_companion/ui/studio-model.js');const p=M.blank();p.width={width};p.height={height};p.layers=[M.rectangle('one')];console.log(JSON.stringify(M.geometry(p)));"
    payload=json.loads(subprocess.check_output(['node','-e',script],cwd=root,text=True))
    assert len(payload['shapes'])==1
    assert all(not shape.get('mask') and shape['data'][6]==0 for shape in payload['shapes'])
    path=tmp_path/'export.json';path.write_text(json.dumps(payload))
    shapes,skipped=load_shapes(path)
    assert len(shapes)==1 and not skipped

@pytest.mark.parametrize('kind',['circle','triangle','diamond'])
def test_primitives_persist(tmp_path,kind):
    p=project();p['layers'][0].update(kind='primitive',primitive=kind,detail=96,
        source='data:image/png;base64,AAAA',tiles=[[0,0,0.5,1,'#ffffff',1]])
    store=StudioStore(tmp_path/'primitive.sqlite3');saved=store.save({'project':p})
    assert store.get(saved['id'])['project']==p
