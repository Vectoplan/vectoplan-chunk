"""An ordered CAD selection can contain both semantic objects and bare cells."""
import re


def validate(payload, maximum):
    children = payload.get("commands")
    group = payload.get("commandId")
    if (not isinstance(group,str) or not re.fullmatch("cad_group_[0-9a-f]{64}",group)
            or payload.get("userId")!="cad_user" or payload.get("sessionId")!="vectoplan-cad"
            or set(payload)-{"commandId","type","userId","sessionId","commands","universeId"}
            or not isinstance(children,list) or not 2<=len(children)<=maximum):
        raise ValueError("Invalid CAD command group.")
    ids={group}
    targets=set()
    for i,child in enumerate(children):
        if not isinstance(child,dict):
            raise ValueError("Invalid CAD command step.")
        step=child.get("commandId")
        if (not isinstance(step,str) or not re.fullmatch("[a-zA-Z0-9_.:-]{1,128}",step) or step in ids
                or child.get("sessionId")!="vectoplan-cad" or child.get("userId")!="cad_user"
                or child.get("metadata")!={"source":"vectoplan-cad","cadCommand":"delete_selection"}
                or "commands" in child or "universeId" in child):
            raise ValueError("Invalid CAD command identity.")
        ids.add(step)
        params=set(child)-{"commandId","type","userId","sessionId","metadata","tool"}
        if child.get("type")=="RemoveObject":
            target=child.get("objectInstanceId")
            if (not isinstance(target,str) or not target.strip() or target in targets
                    or child.get("tool")!="cad-selection" or params!={"objectInstanceId"}):
                raise ValueError("Invalid or repeated CAD selection.")
            targets.add(target)
        elif (child.get("type")=="WorldEdit" and i==len(children)-1
                and params=={"operation","position","clipboard"}
                and child.get("operation")=="paste" and child.get("tool")=="clipboard"
                and child.get("position")==dict(x=0,y=0,z=0)):
            cells=child.get("clipboard")
            if (not isinstance(cells,list) or not 1<=len(cells)<=65536
                    or any(not isinstance(c,dict) or set(c)!={"dx","dy","dz"}
                           or any(type(v) is not int for v in c.values()) for c in cells)):
                raise ValueError("Expected exact CAD clear cells.")
        else:
            raise ValueError("Only CAD selection removal is supported.")


def apply(payload, execute, max_cells):
    # The caller owns a single transaction and the world lock. No savepoint
    # or partial commit. Old individual receipts can survive a rolling upgrade.
    steps=[]
    changed=set()
    dirty=set()
    events=[]
    versions={}
    total=0
    for child in payload["commands"]:
        command=dict(child)
        if payload.get("universeId"):
            command["universeId"]=payload["universeId"]
        log,result=execute(command)
        if log.command_status not in ("applied","noop"):
            raise ValueError("Unconfirmed CAD step.")
        total+=max(log.affected_cell_count or 0,len(result.get("affectedCells") or []),
                   result.get("affectedCellCount") or 0,result.get("clearedCellCount") or 0)
        if total>max_cells:
            raise ValueError("CAD batch exceeds affected cell limit.")
        changed.update(result.get("changedChunks") or log.affected_chunks_json or [])
        dirty.update(result.get("dirtyChunks") or [])
        events.extend(result.get("eventIds") or [])
        versions.update(result.get("chunkVersions") or {})
        steps.append(dict(commandId=log.command_id,commandType=log.command_type,
                          status=log.command_status,changed=bool(log.changed),
                          replayed=bool(result.get("replayed"))))
    return dict(commandType="CadCommandBatch",atomic=True,steps=steps,
                changed=any(row["changed"] for row in steps),changedChunks=sorted(changed),
                dirtyChunks=sorted(dirty|changed),eventIds=list(dict.fromkeys(events)),chunkVersions=versions)
