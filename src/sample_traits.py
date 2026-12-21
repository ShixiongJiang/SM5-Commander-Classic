"""Record one read-only battle sample for the offline trait comparison."""
from combat import Game,Field,battle,ptr,u,HERE
from pathlib import Path
import gzip,json,time,sys

def record(path):
    g=Game(False)
    start=time.monotonic()
    field=last=first=None
    with gzip.open(path,'xt',encoding='utf8',compresslevel=2) as out:
        while time.monotonic()-start<720 and not path.with_suffix('.stop').exists():
            time.sleep(.20)
            try:state=json.loads((HERE/'combat.json').read_text('utf8'))
            except (OSError,ValueError):continue
            if not state.get('enabled') or state.get('pid')!=g.pid:
                if field and time.monotonic()-seen>12:break
                continue
            link=battle(g)
            if not link:continue
            if field is None:
                field=Field(g,link)
                seen=time.monotonic()
            if link!=(field.p,field.a) or g.scene.index!=field.scene.index:break
            frame=ptr(g,field.clock)
            if last and frame<last:break
            if (last and frame-last<15) or abs(frame-state['frame'])>90:continue
            sg=g.read(field.p,0x35200)
            tg=g.read(field.ai,52800)
            if not sg or not tg or not field.good():continue
            groups=field.collect(sg,tg)
            if not groups:continue
            if not first:
                first=frame
                print('Observing',field.scene.title,frame,flush=True)
            bases={i:u(sg,0x2b8+(60+i)*248+40) for i in field.scene.forts
                if u(sg,0x2b8+(60+i)*248+32)==60+i and not u(sg,0x2b8+(60+i)*248+68)&3}
            rows={j:{k:r.get(k) for k in ('role','team','owner','sub','triggered','trait_ready','uses',
                'phase','draws','native_charge','skill','special_hits','troop_hits','fires','remote_fires',
                'musou','special_boost','special_penalty','eligible')} for j,r in state['skills'].items()}
            out.write(json.dumps([g.scene.index,frame,[list(vars(q).values()) for q in groups.values()],
                      bases,rows,state['confusion'],list(state['retreat']),list(state['concealed'])],
                      ensure_ascii=False,separators=(',',':'))+'\n')
            if last is None or frame//300!=last//300:out.flush()
            last=frame
            seen=time.monotonic()
            if frame-first>60*360:break
    print('Sample',first,last,flush=True)
    g.release()

if __name__=='__main__':record(Path(sys.argv[1]))
