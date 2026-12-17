"""TaskFlore's authenticated workspace domains: employees, projects, memory, workflows, schedules.

This module contains storage and scheduling primitives only; it deliberately does not
implement model inference. Workflow execution is submitted to the existing task worker.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from datetime import datetime, time as dtime, timedelta, timezone
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class DomainError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


MEMORY_CATEGORIES = {"preference", "project_context", "employee_knowledge", "task_context", "decision", "workflow_knowledge", "instruction"}
PROJECT_STATUSES = {"planning", "active", "on_hold", "completed", "archived"}
PROJECT_PRIORITIES = {"low", "normal", "high", "urgent"}
EMPLOYEE_AVAILABILITY = {"available", "away", "unavailable"}
AUTOMATION_TYPES = {"once", "daily", "weekly"}


def init_db(db: sqlite3.Connection, now: str, defaults: list[dict]) -> None:
    """Idempotent schema additions; existing tasks/auth/meetings are not rewritten."""
    db.executescript("""
    CREATE TABLE IF NOT EXISTS employees (
      id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, role TEXT NOT NULL,
      specialty TEXT NOT NULL DEFAULT '', initials TEXT NOT NULL DEFAULT '', color TEXT NOT NULL DEFAULT '#7357e8',
      description TEXT NOT NULL DEFAULT '', responsibility TEXT NOT NULL DEFAULT '',
      skills_json TEXT NOT NULL DEFAULT '[]', capabilities_json TEXT NOT NULL DEFAULT '[]',
      availability TEXT NOT NULL DEFAULT 'available', active INTEGER NOT NULL DEFAULT 1,
      builtin INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS employee_events (
      id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT NOT NULL, actor_id INTEGER NOT NULL,
      event TEXT NOT NULL, details_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS projects (
      id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL DEFAULT 'planning', priority TEXT NOT NULL DEFAULT 'normal', due_at TEXT NOT NULL DEFAULT '',
      repo_url TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
      UNIQUE(owner_id,name)
    );
    CREATE TABLE IF NOT EXISTS project_members (
      project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, user_id INTEGER NOT NULL,
      employee_id TEXT NOT NULL DEFAULT '', role TEXT NOT NULL DEFAULT 'member', created_at TEXT NOT NULL,
      PRIMARY KEY(project_id,user_id,employee_id)
    );
    CREATE TABLE IF NOT EXISTS project_activity (
      id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
      actor_id INTEGER NOT NULL, event TEXT NOT NULL, details_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS project_files (
      id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
      name TEXT NOT NULL, path TEXT NOT NULL DEFAULT '', media_type TEXT NOT NULL DEFAULT '', size_bytes INTEGER NOT NULL DEFAULT 0,
      metadata_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, UNIQUE(project_id,path,name)
    );
    CREATE TABLE IF NOT EXISTS memories (
      id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, category TEXT NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL,
      context_type TEXT NOT NULL DEFAULT '', context_id TEXT NOT NULL DEFAULT '', tags_json TEXT NOT NULL DEFAULT '[]',
      content_hash TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
      UNIQUE(owner_id,category,context_type,context_id,content_hash)
    );
    CREATE TABLE IF NOT EXISTS memory_audit (
      id INTEGER PRIMARY KEY AUTOINCREMENT, memory_id TEXT NOT NULL, owner_id INTEGER NOT NULL,
      action TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS workflows (
      id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL DEFAULT 'draft', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS workflow_steps (
      id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
      sequence INTEGER NOT NULL, title TEXT NOT NULL, prompt TEXT NOT NULL, employee_id TEXT NOT NULL DEFAULT 'pm',
      depends_on_json TEXT NOT NULL DEFAULT '[]', condition_json TEXT NOT NULL DEFAULT '{}',
      UNIQUE(workflow_id,sequence)
    );
    CREATE TABLE IF NOT EXISTS workflow_runs (
      id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
      owner_id INTEGER NOT NULL, task_id TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS automations (
      id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, title TEXT NOT NULL, prompt TEXT NOT NULL,
      task_type TEXT NOT NULL DEFAULT 'general', project_id TEXT NOT NULL DEFAULT '', schedule_type TEXT NOT NULL,
      timezone TEXT NOT NULL, local_time TEXT NOT NULL DEFAULT '', weekday INTEGER NOT NULL DEFAULT -1,
      next_run_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, retry_limit INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS automation_runs (
      id TEXT PRIMARY KEY, automation_id TEXT NOT NULL REFERENCES automations(id) ON DELETE CASCADE,
      owner_id INTEGER NOT NULL, scheduled_for TEXT NOT NULL, task_id TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL DEFAULT 'queued', error TEXT NOT NULL DEFAULT '', attempt INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
      UNIQUE(automation_id,scheduled_for,attempt)
    );
    CREATE INDEX IF NOT EXISTS employees_by_active_name ON employees(active,name);
    CREATE INDEX IF NOT EXISTS projects_by_owner_updated ON projects(owner_id,updated_at);
    CREATE INDEX IF NOT EXISTS project_activity_by_project ON project_activity(project_id,id DESC);
    CREATE INDEX IF NOT EXISTS memories_by_owner_category ON memories(owner_id,category,updated_at DESC);
    CREATE INDEX IF NOT EXISTS automation_due ON automations(active,next_run_at);
    CREATE INDEX IF NOT EXISTS automation_runs_by_schedule ON automation_runs(automation_id,scheduled_for DESC);
    CREATE INDEX IF NOT EXISTS workflow_runs_by_workflow ON workflow_runs(workflow_id,created_at DESC);
    """)
    run_columns = {row[1] for row in db.execute("PRAGMA table_info(automation_runs)")}
    if "attempt" not in run_columns:
        db.execute("ALTER TABLE automation_runs ADD COLUMN attempt INTEGER NOT NULL DEFAULT 1")
    task_columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
    if "project_id" not in task_columns:
        db.execute("ALTER TABLE tasks ADD COLUMN project_id TEXT NOT NULL DEFAULT ''")
    if "automation_run_id" not in task_columns:
        db.execute("ALTER TABLE tasks ADD COLUMN automation_run_id TEXT NOT NULL DEFAULT ''")
    if "workflow_id" not in task_columns:
        db.execute("ALTER TABLE tasks ADD COLUMN workflow_id TEXT NOT NULL DEFAULT ''")
    if "condition_json" not in task_columns:
        db.execute("ALTER TABLE tasks ADD COLUMN condition_json TEXT NOT NULL DEFAULT '{}'" )
    db.execute("CREATE INDEX IF NOT EXISTS tasks_by_project_status ON tasks(project_id,status,created_at)")
    for item in defaults:
        db.execute("""INSERT OR IGNORE INTO employees
          (id,name,role,specialty,initials,color,description,responsibility,skills_json,capabilities_json,availability,active,builtin,created_at,updated_at)
          VALUES(?,?,?,?,?,?,?,?,?,?,'available',1,1,?,?)""",
          (item["id"], item["name"], item["id"], item["specialty"], item["initials"], item["color"], item["description"],
           item["responsibility"], json.dumps([item["specialty"]]), json.dumps(item.get("tools", [])), now, now))


def _json(value, fallback):
    try:
        return json.loads(value or "")
    except (TypeError, json.JSONDecodeError):
        return fallback


def _bounded_text(value, name, maximum, required=False):
    if not isinstance(value, str):
        raise DomainError(f"{name} must be text.")
    value = value.strip()
    if required and not value:
        raise DomainError(f"{name} is required.")
    if len(value) > maximum:
        raise DomainError(f"{name} must be at most {maximum} characters.")
    return value


def _string_list(value, name, limit=30, item_limit=100):
    if not isinstance(value, list) or len(value) > limit:
        raise DomainError(f"{name} must be a list with at most {limit} entries.")
    result = []
    for item in value:
        item = _bounded_text(item, name, item_limit, True)
        if item not in result:
            result.append(item)
    return result


def _dict(row):
    if row is None:
        return None
    value = dict(row)
    for field, fallback in (("skills_json", []), ("capabilities_json", []), ("tags_json", []), ("metadata_json", {}), ("depends_on_json", []), ("condition_json", {})):
        if field in value:
            value[field.removesuffix("_json")] = _json(value.pop(field), fallback)
    if "active" in value:
        value["active"] = bool(value["active"])
    if "builtin" in value:
        value["builtin"] = bool(value["builtin"])
    return value


def employee_list(db, offset=0, limit=100, include_inactive=True):
    offset, limit = max(0, int(offset)), min(100, max(1, int(limit)))
    where = "" if include_inactive else "WHERE active=1"
    rows = db.execute(f"SELECT * FROM employees {where} ORDER BY builtin DESC,name LIMIT ? OFFSET ?", (limit, offset)).fetchall()
    out = []
    for row in rows:
        item = _dict(row)
        assigned = db.execute("SELECT id,title,status,updated_at FROM tasks WHERE employee=? AND status IN ('queued','running','blocked','awaiting_approval','awaiting_review','waiting_model') ORDER BY updated_at DESC LIMIT 10", (item["id"],)).fetchall()
        item["assigned_tasks"] = [dict(t) for t in assigned]
        item["assigned_count"] = db.execute("SELECT COUNT(*) FROM tasks WHERE employee=? AND status IN ('queued','running','blocked','awaiting_approval','awaiting_review','waiting_model')", (item["id"],)).fetchone()[0]
        item["completed_count"] = db.execute("SELECT COUNT(*) FROM tasks WHERE employee=? AND status='completed'", (item["id"],)).fetchone()[0]
        item["failed_count"] = db.execute("SELECT COUNT(*) FROM tasks WHERE employee=? AND status='failed'", (item["id"],)).fetchone()[0]
        item["availability"] = "working" if any(t["status"] == "running" for t in assigned) else ("assigned" if item["assigned_count"] and item["availability"] == "available" else item["availability"])
        item["tools"] = item["capabilities"]
        out.append(item)
    total = db.execute(f"SELECT COUNT(*) FROM employees {where}").fetchone()[0]
    return out, total


def employee_save(db, user, data, employee_id, timestamp):
    if not isinstance(data, dict): raise DomainError("Request body must be an object.")
    name = _bounded_text(data.get("name", ""), "Name", 80, True)
    role = _bounded_text(data.get("role", "specialist"), "Role", 50, True).lower()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,49}", role): raise DomainError("Role must start with a letter and contain only letters, digits, underscores, or hyphens.")
    specialty = _bounded_text(data.get("specialty", role.replace("_", " ").title()), "Specialty", 120)
    description = _bounded_text(data.get("description", ""), "Description", 1000)
    responsibility = _bounded_text(data.get("responsibility", ""), "Responsibility", 500)
    skills = _string_list(data.get("skills", []), "Skills")
    capabilities = _string_list(data.get("capabilities", data.get("tools", [])), "Capabilities")
    availability = data.get("availability", "available")
    if availability not in EMPLOYEE_AVAILABILITY: raise DomainError("Availability must be available, away, or unavailable.")
    active = data.get("active", True)
    if not isinstance(active, bool): raise DomainError("Active must be a boolean.")
    color = _bounded_text(data.get("color", "#7357e8"), "Color", 7)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color): raise DomainError("Color must be a six-digit hex color.")
    initials = "".join(word[0] for word in name.split()[:2]).upper()[:3]
    if employee_id:
        row = db.execute("SELECT * FROM employees WHERE id=?", (employee_id,)).fetchone()
        if not row: raise DomainError("Employee not found.", 404)
        if row["builtin"] and name != row["name"]: raise DomainError("Built-in employee names are stable identifiers; edit the other profile fields.", 409)
        db.execute("UPDATE employees SET name=?,role=?,specialty=?,initials=?,color=?,description=?,responsibility=?,skills_json=?,capabilities_json=?,availability=?,active=?,updated_at=? WHERE id=?",
          (name, role, specialty, initials, color, description, responsibility, json.dumps(skills), json.dumps(capabilities), availability, int(active), timestamp, employee_id))
        event = "updated"
    else:
        employee_id = "e-" + uuid.uuid4().hex
        try:
            db.execute("INSERT INTO employees(id,name,role,specialty,initials,color,description,responsibility,skills_json,capabilities_json,availability,active,builtin,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?, ?,0,?,?)",
              (employee_id,name,role,specialty,initials,color,description,responsibility,json.dumps(skills),json.dumps(capabilities),availability,int(active),timestamp,timestamp))
        except sqlite3.IntegrityError as exc: raise DomainError("An employee with that name already exists.", 409) from exc
        event = "created"
    db.execute("INSERT INTO employee_events(employee_id,actor_id,event,details_json,created_at) VALUES(?,?,?,?,?)", (employee_id, user["id"], event, json.dumps({"name":name,"role":role}), timestamp))
    return _dict(db.execute("SELECT * FROM employees WHERE id=?", (employee_id,)).fetchone())


def employee_delete(db, employee_id, user, timestamp):
    row = db.execute("SELECT * FROM employees WHERE id=?", (employee_id,)).fetchone()
    if not row: raise DomainError("Employee not found.", 404)
    if row["builtin"]: raise DomainError("Built-in employee profiles cannot be deleted. Deactivate them instead.", 409)
    active = db.execute("SELECT COUNT(*) FROM tasks WHERE employee=? AND status IN ('queued','running','blocked','awaiting_approval','awaiting_review','waiting_model')", (employee_id,)).fetchone()[0]
    history = db.execute("SELECT COUNT(*) FROM tasks WHERE employee=?", (employee_id,)).fetchone()[0]
    if active or history: raise DomainError("This employee has task assignments or history. Deactivate the profile to preserve the audit trail.", 409)
    db.execute("INSERT INTO employee_events(employee_id,actor_id,event,created_at) VALUES(?,?,?,?)", (employee_id,user["id"],"deleted",timestamp))
    db.execute("DELETE FROM employees WHERE id=?", (employee_id,))
    return {"ok": True, "id": employee_id}


def _owned_project(db, project_id, owner_id):
    row = db.execute("SELECT * FROM projects WHERE id=? AND owner_id=?", (project_id, owner_id)).fetchone()
    if not row: raise DomainError("Project not found.", 404)
    return row


def _project_dict(db, row):
    item = dict(row)
    item["members"] = [dict(m) for m in db.execute("SELECT user_id,employee_id,role,created_at FROM project_members WHERE project_id=? ORDER BY role,employee_id", (item["id"],))]
    item["task_counts"] = {r["status"]:r["n"] for r in db.execute("SELECT status,COUNT(*) n FROM tasks WHERE project_id=? GROUP BY status", (item["id"],))}
    item["task_count"] = sum(item["task_counts"].values())
    item["progress"] = round(100*item["task_counts"].get("completed",0)/max(1,item["task_count"]))
    item["files"] = [dict(f) | {"metadata":_json(f["metadata_json"],{})} for f in db.execute("SELECT * FROM project_files WHERE project_id=? ORDER BY created_at DESC LIMIT 100", (item["id"],))]
    return item


def _repo(value):
    value = _bounded_text(value, "Repository URL", 300)
    if not value: return ""
    p = urlparse(value)
    if p.scheme != "https" or p.hostname not in {"github.com", "www.github.com"} or p.username or p.password or p.query or p.fragment or not re.fullmatch(r"/[^/]+/[^/]+/?", p.path):
        raise DomainError("Repository URL must be a public GitHub owner/repository URL.")
    return f"https://github.com/{p.path.strip('/').removesuffix('.git')}"


def project_save(db, user, data, project_id, timestamp):
    if not isinstance(data,dict): raise DomainError("Request body must be an object.")
    name = _bounded_text(data.get("name",""),"Name",120,True)
    description = _bounded_text(data.get("description",""),"Description",4000)
    status = data.get("status","planning")
    priority = data.get("priority","normal")
    if status not in PROJECT_STATUSES: raise DomainError("Invalid project status.")
    if priority not in PROJECT_PRIORITIES: raise DomainError("Invalid project priority.")
    due_at = _bounded_text(data.get("due_at",""),"Deadline",40)
    if due_at:
        try:
            parsed = datetime.fromisoformat(due_at.replace("Z","+00:00"))
            if parsed.tzinfo is None: raise ValueError
            due_at = parsed.astimezone(timezone.utc).isoformat(timespec="seconds")
        except ValueError as exc: raise DomainError("Deadline must be an ISO date/time with timezone.") from exc
    repo_url = _repo(data.get("repo_url",""))
    members = data.get("employee_ids",[])
    if not isinstance(members,list) or len(members)>100: raise DomainError("employee_ids must be a list of at most 100 employee IDs.")
    for eid in members:
        if not db.execute("SELECT 1 FROM employees WHERE id=? AND active=1", (str(eid),)).fetchone(): raise DomainError("Project members must be active TaskFlore employees.")
    if project_id:
        _owned_project(db,project_id,user["id"])
        db.execute("UPDATE projects SET name=?,description=?,status=?,priority=?,due_at=?,repo_url=?,updated_at=? WHERE id=?",(name,description,status,priority,due_at,repo_url,timestamp,project_id))
        db.execute("DELETE FROM project_members WHERE project_id=? AND employee_id<>''",(project_id,))
        event="updated"
    else:
        project_id=str(uuid.uuid4())
        try: db.execute("INSERT INTO projects(id,owner_id,name,description,status,priority,due_at,repo_url,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(project_id,user["id"],name,description,status,priority,due_at,repo_url,timestamp,timestamp))
        except sqlite3.IntegrityError as exc: raise DomainError("A project with that name already exists.",409) from exc
        event="created"
    for eid in dict.fromkeys(str(x) for x in members): db.execute("INSERT OR IGNORE INTO project_members(project_id,user_id,employee_id,role,created_at) VALUES(?,?,?,'member',?)",(project_id,user["id"],eid,timestamp))
    db.execute("INSERT INTO project_activity(project_id,actor_id,event,details_json,created_at) VALUES(?,?,?,?,?)",(project_id,user["id"],event,json.dumps({"name":name}),timestamp))
    return _project_dict(db,_owned_project(db,project_id,user["id"]))


def project_delete(db, project_id, user):
    row=_owned_project(db,project_id,user["id"])
    busy=db.execute("SELECT COUNT(*) FROM tasks WHERE project_id=? AND status IN ('queued','running','blocked','awaiting_approval','awaiting_review','waiting_model')",(project_id,)).fetchone()[0]
    if busy: raise DomainError("Project has active tasks. Complete or cancel them before deleting the project.",409)
    # Keep durable task history while detaching it from the deleted project.
    detached=db.execute("SELECT COUNT(*) FROM tasks WHERE project_id=?",(project_id,)).fetchone()[0]
    db.execute("UPDATE tasks SET project_id='',updated_at=updated_at WHERE project_id=?",(project_id,))
    db.execute("DELETE FROM projects WHERE id=? AND owner_id=?",(project_id,user["id"]))
    return {"ok":True,"id":project_id,"detached_tasks":detached}


def memory_list(db, owner_id, query="", category="", context_type="", context_id="", limit=100, offset=0):
    limit=min(100,max(1,int(limit)));offset=max(0,int(offset));where=["owner_id=?"];args=[owner_id]
    if category:
        if category not in MEMORY_CATEGORIES: raise DomainError("Invalid memory category.")
        where.append("category=?");args.append(category)
    if context_type: where.append("context_type=?");args.append(context_type[:50])
    if context_id: where.append("context_id=?");args.append(context_id[:100])
    if query:
        query=_bounded_text(query,"Search",200)
        where.append("(title LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\')")
        escaped=query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_');args.extend((f"%{escaped}%",f"%{escaped}%"))
    clause=" AND ".join(where)
    rows=db.execute(f"SELECT * FROM memories WHERE {clause} ORDER BY updated_at DESC LIMIT ? OFFSET ?",(*args,limit,offset)).fetchall()
    total=db.execute(f"SELECT COUNT(*) FROM memories WHERE {clause}",args).fetchone()[0]
    return [_dict(row) for row in rows],total


def memory_save(db,user,data,memory_id,timestamp):
    if not isinstance(data,dict): raise DomainError("Request body must be an object.")
    category=data.get("category")
    if category not in MEMORY_CATEGORIES: raise DomainError("Choose a supported memory category.")
    title=_bounded_text(data.get("title",""),"Title",160,True)
    content=_bounded_text(data.get("content",""),"Content",12000,True)
    context_type=_bounded_text(data.get("context_type",""),"Context type",50)
    context_id=_bounded_text(data.get("context_id",""),"Context ID",100)
    tags=_string_list(data.get("tags",[]),"Tags",20,40)
    digest=hashlib.sha256(content.casefold().encode()).hexdigest()
    if memory_id:
        row=db.execute("SELECT id FROM memories WHERE id=? AND owner_id=?",(memory_id,user["id"])).fetchone()
        if not row: raise DomainError("Memory not found.",404)
        db.execute("UPDATE memories SET category=?,title=?,content=?,context_type=?,context_id=?,tags_json=?,content_hash=?,updated_at=? WHERE id=? AND owner_id=?",(category,title,content,context_type,context_id,json.dumps(tags),digest,timestamp,memory_id,user["id"]))
        action="updated"
    else:
        duplicate=db.execute("SELECT * FROM memories WHERE owner_id=? AND category=? AND context_type=? AND context_id=? AND content_hash=?",(user["id"],category,context_type,context_id,digest)).fetchone()
        if duplicate: return _dict(duplicate),False
        memory_id=str(uuid.uuid4())
        db.execute("INSERT INTO memories(id,owner_id,category,title,content,context_type,context_id,tags_json,content_hash,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(memory_id,user["id"],category,title,content,context_type,context_id,json.dumps(tags),digest,timestamp,timestamp))
        action="created"
    db.execute("INSERT INTO memory_audit(memory_id,owner_id,action,created_at) VALUES(?,?,?,?)",(memory_id,user["id"],action,timestamp))
    row=db.execute("SELECT * FROM memories WHERE id=? AND owner_id=?",(memory_id,user["id"])).fetchone()
    return _dict(row),True


def memory_delete(db,user,memory_id,timestamp):
    if not db.execute("SELECT 1 FROM memories WHERE id=? AND owner_id=?",(memory_id,user["id"])).fetchone(): raise DomainError("Memory not found.",404)
    db.execute("DELETE FROM memories WHERE id=? AND owner_id=?",(memory_id,user["id"]))
    db.execute("INSERT INTO memory_audit(memory_id,owner_id,action,created_at) VALUES(?,?,?,?)",(memory_id,user["id"],"deleted",timestamp))
    return {"ok":True,"id":memory_id}


def _next_schedule(schedule_type,timezone_name,local_time,weekday,after):
    try: zone=ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError,ValueError) as exc: raise DomainError("Use a valid IANA timezone, such as Asia/Dhaka.") from exc
    if schedule_type not in AUTOMATION_TYPES: raise DomainError("Schedule type must be once, daily, or weekly.")
    if schedule_type=="once":
        try: dt=datetime.fromisoformat(local_time.replace("Z","+00:00"))
        except ValueError as exc: raise DomainError("One-time run_at must be an ISO date/time with timezone.") from exc
        if dt.tzinfo is None: raise DomainError("One-time run_at must include a timezone offset.")
        if dt.astimezone(timezone.utc)<=after: raise DomainError("One-time run_at must be in the future.")
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    try: hour,minute=map(int,local_time.split(":"))
    except (ValueError,AttributeError) as exc: raise DomainError("Recurring local_time must use HH:MM.") from exc
    if hour not in range(24) or minute not in range(60): raise DomainError("Recurring local_time must use HH:MM.")
    if schedule_type=="weekly" and weekday not in range(7): raise DomainError("Weekly weekday must be 0 (Monday) through 6 (Sunday).")
    current=after.astimezone(zone)
    for delta in range(0,9):
        day=(current.date()+timedelta(days=delta))
        if schedule_type=="weekly" and day.weekday()!=weekday: continue
        naive=datetime.combine(day,dtime(hour,minute))
        # Skip nonexistent wall times at DST boundaries; choose the first valid minute.
        candidate=None
        for add in range(181):
            trial=naive+timedelta(minutes=add)
            zoned=trial.replace(tzinfo=zone,fold=0)
            if zoned.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)==trial:
                candidate=zoned;break
        if candidate and candidate.astimezone(timezone.utc)>after:
            return candidate.astimezone(timezone.utc).isoformat(timespec="seconds")
    raise DomainError("Could not calculate the next schedule occurrence.",500)


def automation_save(db,user,data,automation_id,timestamp):
    if not isinstance(data,dict): raise DomainError("Request body must be an object.")
    title=_bounded_text(data.get("title",""),"Title",120,True)
    prompt=_bounded_text(data.get("prompt",""),"Prompt",8000,True)
    task_type=data.get("task_type","general")
    if task_type not in {"general","research","development","workflow","manager_chat"}: raise DomainError("Unsupported scheduled task type.")
    project_id=_bounded_text(data.get("project_id",""),"Project ID",80)
    if project_id: _owned_project(db,project_id,user["id"])
    schedule_type=data.get("schedule_type","once")
    timezone_name=_bounded_text(data.get("timezone","UTC"),"Timezone",80,True)
    local_time=_bounded_text(data.get("local_time",data.get("run_at","")),"Schedule time",40,True)
    weekday=data.get("weekday",-1)
    if not isinstance(weekday,int) or isinstance(weekday,bool): raise DomainError("weekday must be an integer.")
    retry_limit=data.get("retry_limit",0)
    if not isinstance(retry_limit,int) or isinstance(retry_limit,bool) or retry_limit not in range(4): raise DomainError("retry_limit must be between 0 and 3.")
    active=data.get("active",True)
    if not isinstance(active,bool): raise DomainError("active must be a boolean.")
    after=datetime.now(timezone.utc)
    next_at=_next_schedule(schedule_type,timezone_name,local_time,weekday,after) if active else ""
    if automation_id:
        row=db.execute("SELECT * FROM automations WHERE id=? AND owner_id=?",(automation_id,user["id"])).fetchone()
        if not row: raise DomainError("Automation not found.",404)
        if db.execute("SELECT 1 FROM automation_runs WHERE automation_id=? AND status='queued' LIMIT 1",(automation_id,)).fetchone(): raise DomainError("An automation with a queued run cannot be edited yet.",409)
        db.execute("UPDATE automations SET title=?,prompt=?,task_type=?,project_id=?,schedule_type=?,timezone=?,local_time=?,weekday=?,next_run_at=?,active=?,retry_limit=?,updated_at=? WHERE id=? AND owner_id=?",(title,prompt,task_type,project_id,schedule_type,timezone_name,local_time,weekday,next_at,int(active),retry_limit,timestamp,automation_id,user["id"]))
    else:
        automation_id=str(uuid.uuid4())
        db.execute("INSERT INTO automations(id,owner_id,title,prompt,task_type,project_id,schedule_type,timezone,local_time,weekday,next_run_at,active,retry_limit,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(automation_id,user["id"],title,prompt,task_type,project_id,schedule_type,timezone_name,local_time,weekday,next_at,int(active),retry_limit,timestamp,timestamp))
    return dict(db.execute("SELECT * FROM automations WHERE id=?",(automation_id,)).fetchone())


def dispatch_due(connect, now_fn):
    """Idempotently enqueue due schedules; task execution remains with TaskFlore's existing worker."""
    count=0;current=now_fn()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        due=db.execute("SELECT * FROM automations WHERE active=1 AND next_run_at<>'' AND next_run_at<=? ORDER BY next_run_at,id LIMIT 25",(current,)).fetchall()
        for automation in due:
            scheduled=automation["next_run_at"]
            run_id=str(uuid.uuid4());task_id=str(uuid.uuid4())
            inserted=db.execute("INSERT OR IGNORE INTO automation_runs(id,automation_id,owner_id,scheduled_for,status,created_at) VALUES(?,?,?,?,?,?)",(run_id,automation["id"],automation["owner_id"],scheduled,"queued",current)).rowcount
            if not inserted:
                continue
            prompt=automation["prompt"]
            sensitive=bool(re.search(r"\b(send|publish|post|purchase|buy|delete|remove|transfer|pay|charge|email|message|deploy|merge|share|invite)\b",prompt,re.I)) or automation["task_type"]=="development"
            employee={"research":"research","development":"developer","workflow":"pm","manager_chat":"pm"}.get(automation["task_type"],"pm")
            title=automation["title"][:110]
            phase="plan" if automation["task_type"]=="workflow" else "prepare"
            db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,requires_approval,task_type,repo_url,phase,project_id,automation_run_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (task_id,title,prompt,employee,"awaiting_approval" if sensitive else "queued",current,current,int(sensitive),automation["task_type"],"",phase,automation["project_id"],run_id))
            db.execute("UPDATE automation_runs SET task_id=? WHERE id=?",(task_id,run_id))
            db.execute("INSERT INTO task_logs(task_id,created_at,level,message) VALUES(?,?,?,?)",(task_id,current,"info","Created by a persisted timezone-aware automation schedule."))
            if automation["schedule_type"]=="once":
                db.execute("UPDATE automations SET active=0,next_run_at='',updated_at=? WHERE id=?",(current,automation["id"]))
            else:
                after=datetime.fromisoformat(scheduled.replace("Z","+00:00"))
                next_at=_next_schedule(automation["schedule_type"],automation["timezone"],automation["local_time"],automation["weekday"],after)
                db.execute("UPDATE automations SET next_run_at=?,updated_at=? WHERE id=?",(next_at,current,automation["id"]))
            count+=1
    return count


def sync_automation_runs(db, current):
    rows=db.execute("""SELECT r.*,t.status task_status,t.error task_error,a.retry_limit,a.title automation_title,a.prompt,a.task_type,a.project_id
      FROM automation_runs r JOIN tasks t ON t.id=r.task_id JOIN automations a ON a.id=r.automation_id
      WHERE r.status='queued' AND t.status IN ('completed','failed','cancelled')""").fetchall()
    for row in rows:
        db.execute("UPDATE automation_runs SET status=?,error=? WHERE id=? AND status='queued'",(row["task_status"],row["task_error"],row["id"]))
        if row["task_status"]!="failed" or row["attempt"]>row["retry_limit"]:continue
        retry_id=str(uuid.uuid4());task_id=str(uuid.uuid4());attempt=row["attempt"]+1
        db.execute("INSERT OR IGNORE INTO automation_runs(id,automation_id,owner_id,scheduled_for,task_id,status,attempt,created_at) VALUES(?,?,?,?,?,'queued',?,?)",(retry_id,row["automation_id"],row["owner_id"],row["scheduled_for"],task_id,attempt,current))
        if not db.execute("SELECT 1 FROM automation_runs WHERE id=?",(retry_id,)).fetchone():continue
        sensitive=bool(re.search(r"\b(send|publish|post|purchase|buy|delete|remove|transfer|pay|charge|email|message|deploy|merge|share|invite)\b",row["prompt"],re.I)) or row["task_type"]=="development"
        status="awaiting_approval" if sensitive else "queued"
        employee={"research":"research","development":"developer","workflow":"pm","manager_chat":"pm"}.get(row["task_type"],"pm")
        db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,requires_approval,task_type,phase,project_id,automation_run_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(task_id,row["automation_title"][:110],row["prompt"],employee,status,current,current,int(sensitive),row["task_type"],"plan" if row["task_type"]=="workflow" else "prepare",row["project_id"],retry_id))
        db.execute("UPDATE automation_runs SET task_id=? WHERE id=?",(task_id,retry_id))
        db.execute("INSERT INTO task_logs(task_id,created_at,level,message) VALUES(?,?,?,?)",(task_id,current,"warning",f"Scheduled task retry {attempt} of {row['retry_limit']} after a recorded failure."))


def workflow_dict(db,row):
    out=dict(row)
    out["steps"]=[_dict(step) for step in db.execute("SELECT * FROM workflow_steps WHERE workflow_id=? ORDER BY sequence",(out["id"],))]
    out["runs"]=[dict(run) for run in db.execute("SELECT r.*,t.title task_title,t.status task_status,t.error task_error FROM workflow_runs r LEFT JOIN tasks t ON t.id=r.task_id WHERE r.workflow_id=? ORDER BY r.created_at DESC LIMIT 20",(out["id"],))]
    return out


def workflow_save(db,user,data,workflow_id,timestamp):
    if not isinstance(data,dict): raise DomainError("Request body must be an object.")
    title=_bounded_text(data.get("title",""),"Title",120,True);description=_bounded_text(data.get("description",""),"Description",2000)
    steps=data.get("steps",[])
    if not isinstance(steps,list) or len(steps)>30: raise DomainError("A workflow may contain at most 30 steps.")
    parsed=[]
    for index,step in enumerate(steps):
        if not isinstance(step,dict): raise DomainError("Each workflow step must be an object.")
        sid=str(step.get("id") or uuid.uuid4());stitle=_bounded_text(step.get("title",""),"Step title",120,True);prompt=_bounded_text(step.get("prompt",""),"Step prompt",2000,True)
        employee_id=_bounded_text(step.get("employee_id","pm"),"Employee ID",80,True)
        if not db.execute("SELECT 1 FROM employees WHERE id=? AND active=1",(employee_id,)).fetchone(): raise DomainError("Workflow steps must refer to an active employee.")
        deps=step.get("depends_on",[])
        if not isinstance(deps,list) or any(not isinstance(x,str) for x in deps): raise DomainError("Step dependencies must be a list of step IDs.")
        condition=step.get("condition",{})
        if not isinstance(condition,dict) or set(condition)-{"run_if_dependency_status"} or len(json.dumps(condition))>1000: raise DomainError("Step condition may only contain run_if_dependency_status.")
        expected=condition.get("run_if_dependency_status")
        if expected is not None and (expected not in {"completed","failed"} or not deps): raise DomainError("Conditional steps need dependencies and a completed/failed status condition.")
        parsed.append({"id":sid,"sequence":index,"title":stitle,"prompt":prompt,"employee_id":employee_id,"depends_on":deps,"condition":condition})
    if sum(step["employee_id"]=="developer" for step in parsed)>1: raise DomainError("A saved workflow may include at most one repository developer task.")
    ids={step["id"] for step in parsed}
    if len(ids)!=len(parsed): raise DomainError("Workflow step IDs must be unique.")
    for step in parsed:
        if any(dep not in ids or dep==step["id"] for dep in step["depends_on"]): raise DomainError("Workflow dependencies must refer to another step in this workflow.")
    # Validate dependency graph acyclic.
    graph={step["id"]:step["depends_on"] for step in parsed};visiting=set();visited=set()
    def visit(node):
        if node in visiting: raise DomainError("Workflow dependencies cannot contain a cycle.")
        if node in visited:return
        visiting.add(node)
        for dep in graph[node]:visit(dep)
        visiting.remove(node);visited.add(node)
    for node in graph:visit(node)
    if workflow_id:
        row=db.execute("SELECT * FROM workflows WHERE id=? AND owner_id=?",(workflow_id,user["id"])).fetchone()
        if not row:raise DomainError("Workflow not found.",404)
        active=db.execute("SELECT 1 FROM workflow_runs r JOIN tasks t ON t.id=r.task_id WHERE r.workflow_id=? AND t.status IN ('queued','running','blocked','awaiting_approval','awaiting_review','waiting_model') LIMIT 1",(workflow_id,)).fetchone()
        if active:raise DomainError("A running workflow cannot be edited.",409)
        db.execute("UPDATE workflows SET title=?,description=?,updated_at=? WHERE id=?",(title,description,timestamp,workflow_id))
        db.execute("DELETE FROM workflow_steps WHERE workflow_id=?",(workflow_id,))
    else:
        workflow_id=str(uuid.uuid4());db.execute("INSERT INTO workflows(id,owner_id,title,description,created_at,updated_at) VALUES(?,?,?,?,?,?)",(workflow_id,user["id"],title,description,timestamp,timestamp))
    for step in parsed:db.execute("INSERT INTO workflow_steps(id,workflow_id,sequence,title,prompt,employee_id,depends_on_json,condition_json) VALUES(?,?,?,?,?,?,?,?)",(step["id"],workflow_id,step["sequence"],step["title"],step["prompt"],step["employee_id"],json.dumps(step["depends_on"]),json.dumps(step["condition"])))
    return workflow_dict(db,db.execute("SELECT * FROM workflows WHERE id=?",(workflow_id,)).fetchone())


def make_handler(connect, now_fn):
    """HTTP route adapter. Returns None for routes owned by app.py."""
    def handle(handler,method,path,user,data=None):
        from urllib.parse import urlparse
        path=urlparse(path).path;query=parse_qs(urlparse(handler.path).query);uid=user["id"];stamp=now_fn()
        try:
            with connect() as db:
                if path=="/api/employees":
                    if method=="GET":
                        offset=int(query.get("offset",["0"])[0]);limit=int(query.get("limit",["100"])[0]);rows,total=employee_list(db,offset,limit,query.get("active",["true"])[0]!="false")
                        if "limit" in query or "offset" in query:return 200,{"items":rows,"total":total,"offset":offset,"limit":min(100,limit)}
                        return 200,rows
                    if method=="POST":return 201,employee_save(db,user,data,None,stamp)
                m=re.fullmatch(r"/api/employees/([A-Za-z0-9_-]{1,80})(?:/(activity))?",path)
                if m:
                    eid,sub=m.groups()
                    if method=="GET":
                        if sub:
                            if not db.execute("SELECT 1 FROM employees WHERE id=?",(eid,)).fetchone():raise DomainError("Employee not found.",404)
                            events=[dict(r) for r in db.execute("SELECT event,details_json,created_at FROM employee_events WHERE employee_id=? ORDER BY id DESC LIMIT 100",(eid,))]
                            return 200,{"events":[dict(e)|{"details":_json(e.pop("details_json"),{})} for e in events],"tasks":[dict(r) for r in db.execute("SELECT id,title,status,created_at,updated_at,error FROM tasks WHERE employee=? ORDER BY created_at DESC LIMIT 50",(eid,))]}
                        row=db.execute("SELECT * FROM employees WHERE id=?",(eid,)).fetchone()
                        if not row:raise DomainError("Employee not found.",404)
                        return 200,_dict(row)
                    if method in {"PUT","PATCH"}:return 200,employee_save(db,user,data,eid,stamp)
                    if method=="DELETE":return 200,employee_delete(db,eid,user,stamp)
                if path=="/api/projects":
                    if method=="GET":
                        rows=db.execute("SELECT * FROM projects WHERE owner_id=? ORDER BY updated_at DESC LIMIT 100",(uid,)).fetchall();return 200,[_project_dict(db,r) for r in rows]
                    if method=="POST":return 201,project_save(db,user,data,None,stamp)
                m=re.fullmatch(r"/api/projects/([\w-]+)(?:/(tasks|activity|files|repository))?",path)
                if m:
                    pid,sub=m.groups();project=_owned_project(db,pid,uid)
                    if method=="GET":
                        if sub=="tasks":
                            rows=db.execute("SELECT * FROM tasks WHERE project_id=? ORDER BY created_at DESC LIMIT 200",(pid,)).fetchall()
                            import app as task_app
                            return 200,[task_app.task_dict(r,db) for r in rows]
                        if sub=="activity":return 200,[dict(r)|{"details":_json(r["details_json"],{})} for r in db.execute("SELECT * FROM project_activity WHERE project_id=? ORDER BY id DESC LIMIT 100",(pid,))]
                        if sub=="files":return 200,[dict(r)|{"metadata":_json(r["metadata_json"],{})} for r in db.execute("SELECT * FROM project_files WHERE project_id=? ORDER BY created_at DESC LIMIT 100",(pid,))]
                        if sub=="repository":return 200,{"configured":bool(project["repo_url"]),"url":project["repo_url"],"provider":"public-github-clone" if project["repo_url"] else "unconfigured","commits":"not connected","pull_requests":"not connected"}
                        return 200,_project_dict(db,project)
                    if method in {"PUT","PATCH"} and not sub:return 200,project_save(db,user,data,pid,stamp)
                    if method=="DELETE" and not sub:return 200,project_delete(db,pid,user)
                    if method=="POST" and sub=="tasks":
                        if not isinstance(data,dict):raise DomainError("Request body must be an object.")
                        prompt=_bounded_text(data.get("prompt",""),"Prompt",8000,True);employee_id=_bounded_text(data.get("employee_id","pm"),"Employee ID",80,True)
                        if not db.execute("SELECT 1 FROM employees WHERE id=? AND active=1 AND availability<>'unavailable'",(employee_id,)).fetchone():raise DomainError("Choose an available, active employee.")
                        import app as task_app
                        taskid=str(uuid.uuid4());approval=task_app.is_sensitive(prompt);status="awaiting_approval" if approval else "queued"
                        db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,requires_approval,task_type,phase,project_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(taskid,prompt.splitlines()[0][:110],prompt,employee_id,status,stamp,stamp,int(approval),"general","prepare",pid))
                        db.execute("INSERT INTO task_logs(task_id,created_at,level,message) VALUES(?,?,?,?)",(taskid,stamp,"info","Project task queued through the existing TaskFlore worker."))
                        db.execute("INSERT INTO project_activity(project_id,actor_id,event,details_json,created_at) VALUES(?,?,?,?,?)",(pid,uid,"task_created",json.dumps({"task_id":taskid}),stamp))
                        row=db.execute("SELECT * FROM tasks WHERE id=?",(taskid,)).fetchone();return 201,task_app.task_dict(row,db)
                    if method=="POST" and sub=="files":
                        if not isinstance(data,dict):raise DomainError("Request body must be an object.")
                        name=_bounded_text(data.get("name",""),"File name",240,True);fpath=_bounded_text(data.get("path",""),"Path",500);media=_bounded_text(data.get("media_type",""),"Media type",100);size=data.get("size_bytes",0);meta=data.get("metadata",{})
                        if not isinstance(size,int) or isinstance(size,bool) or size<0 or size>2**63-1:raise DomainError("size_bytes must be a non-negative integer.")
                        if not isinstance(meta,dict) or len(json.dumps(meta))>4000:raise DomainError("metadata must be a small JSON object.")
                        fid=str(uuid.uuid4());db.execute("INSERT INTO project_files(id,project_id,name,path,media_type,size_bytes,metadata_json,created_at) VALUES(?,?,?,?,?,?,?,?)",(fid,pid,name,fpath,media,size,json.dumps(meta),stamp));db.execute("INSERT INTO project_activity(project_id,actor_id,event,details_json,created_at) VALUES(?,?,?,?,?)",(pid,uid,"file_metadata_added",json.dumps({"name":name,"path":fpath}),stamp));return 201,dict(db.execute("SELECT * FROM project_files WHERE id=?",(fid,)).fetchone())
                if path=="/api/memory":
                    if method=="GET":
                        rows,total=memory_list(db,uid,query.get("q",[""])[0],query.get("category",[""])[0],query.get("context_type",[""])[0],query.get("context_id",[""])[0],int(query.get("limit",["100"])[0]),int(query.get("offset",["0"])[0]));return 200,{"items":rows,"total":total}
                    if method=="POST":
                        item,created=memory_save(db,user,data,None,stamp);return (201 if created else 200),item
                m=re.fullmatch(r"/api/memory/([\w-]+)",path)
                if m:
                    mid=m.group(1)
                    if method in {"PUT","PATCH"}:item,_=memory_save(db,user,data,mid,stamp);return 200,item
                    if method=="DELETE":return 200,memory_delete(db,user,mid,stamp)
                if path=="/api/workflows":
                    if method=="GET":return 200,[workflow_dict(db,r) for r in db.execute("SELECT * FROM workflows WHERE owner_id=? ORDER BY updated_at DESC LIMIT 100",(uid,))]
                    if method=="POST":return 201,workflow_save(db,user,data,None,stamp)
                m=re.fullmatch(r"/api/workflows/([\w-]+)(?:/(run|runs))?",path)
                if m:
                    wid,sub=m.groups();row=db.execute("SELECT * FROM workflows WHERE id=? AND owner_id=?",(wid,uid)).fetchone()
                    if not row:raise DomainError("Workflow not found.",404)
                    if method=="GET":return 200,workflow_dict(db,row)
                    if method in {"PUT","PATCH"} and not sub:return 200,workflow_save(db,user,data,wid,stamp)
                    if method=="POST" and sub=="run":
                        steps=[_dict(s) for s in db.execute("SELECT * FROM workflow_steps WHERE workflow_id=? ORDER BY sequence",(wid,))]
                        if not steps:raise DomainError("Add at least one step before running this workflow.",409)
                        active=db.execute("SELECT 1 FROM workflow_runs r JOIN tasks t ON t.id=r.task_id WHERE r.workflow_id=? AND t.status IN ('queued','running','blocked','awaiting_approval','awaiting_review','waiting_model') LIMIT 1",(wid,)).fetchone()
                        if active:raise DomainError("This workflow already has active work.",409)
                        taskid=str(uuid.uuid4());runid=str(uuid.uuid4());prompt="Run this saved workflow plan using the existing TaskFlore workflow worker. Follow the listed step order, dependency rules, and conditions; do not claim integrations that are not available.\n\n"+"\n".join(f"{i+1}. [{step['employee_id']}] {step['title']}: {step['prompt']} (depends on {', '.join(step['depends_on']) or 'none'}; condition {json.dumps(step['condition'])})" for i,step in enumerate(steps))
                        sensitive=bool(re.search(r"\b(send|publish|post|purchase|buy|delete|remove|transfer|pay|charge|email|message|deploy|merge|share|invite)\b",prompt,re.I))
                        db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,requires_approval,task_type,phase,workflow_id) VALUES(?,?,?,'pm',?,?,?,?,'workflow','plan',?)",(taskid,row["title"],prompt,"awaiting_approval" if sensitive else "queued",stamp,stamp,int(sensitive),wid))
                        db.execute("INSERT INTO workflow_runs(id,workflow_id,owner_id,task_id,status,created_at) VALUES(?,?,?,?,?,?)",(runid,wid,uid,taskid,"queued",stamp));db.execute("UPDATE workflows SET status='active',updated_at=? WHERE id=?",(stamp,wid));db.execute("INSERT INTO task_logs(task_id,created_at,level,message) VALUES(?,?,?,?)",(taskid,stamp,"info","Started from saved workflow definition; execution is handled by the existing TaskFlore worker."))
                        return 201,{"run_id":runid,"task_id":taskid,"status":"queued"}
                    if method=="DELETE" and not sub:
                        active=db.execute("SELECT 1 FROM workflow_runs r JOIN tasks t ON t.id=r.task_id WHERE r.workflow_id=? AND t.status IN ('queued','running','blocked','awaiting_approval','awaiting_review','waiting_model') LIMIT 1",(wid,)).fetchone()
                        if active:raise DomainError("Cancel active workflow tasks before deleting the definition.",409)
                        db.execute("DELETE FROM workflows WHERE id=?",(wid,));return 200,{"ok":True,"id":wid}
                if path=="/api/automations":
                    if method=="GET":return 200,[dict(r) for r in db.execute("SELECT * FROM automations WHERE owner_id=? ORDER BY active DESC,next_run_at LIMIT 100",(uid,))]
                    if method=="POST":return 201,automation_save(db,user,data,None,stamp)
                m=re.fullmatch(r"/api/automations/([\w-]+)(?:/(pause|resume|runs))?",path)
                if m:
                    aid,sub=m.groups();row=db.execute("SELECT * FROM automations WHERE id=? AND owner_id=?",(aid,uid)).fetchone()
                    if not row:raise DomainError("Automation not found.",404)
                    if method=="GET" and sub=="runs":return 200,[dict(r) for r in db.execute("SELECT r.*,t.title task_title,t.status task_status,t.error task_error FROM automation_runs r LEFT JOIN tasks t ON t.id=r.task_id WHERE r.automation_id=? ORDER BY r.scheduled_for DESC,r.attempt DESC LIMIT 100",(aid,))]
                    if method=="GET":return 200,{"automation":dict(row),"runs":[dict(r) for r in db.execute("SELECT r.*,t.title task_title,t.status task_status,t.error task_error FROM automation_runs r LEFT JOIN tasks t ON t.id=r.task_id WHERE r.automation_id=? ORDER BY r.scheduled_for DESC,r.attempt DESC LIMIT 100",(aid,))]}
                    if method in {"PUT","PATCH"} and not sub:return 200,automation_save(db,user,data,aid,stamp)
                    if method=="POST" and sub in {"pause","resume"}:
                        if sub=="resume":
                            if row["schedule_type"]=="once" and not row["next_run_at"]:raise DomainError("A completed one-time schedule cannot be resumed; create another schedule.",409)
                            next_at=_next_schedule(row["schedule_type"],row["timezone"],row["local_time"],row["weekday"],datetime.now(timezone.utc))
                            db.execute("UPDATE automations SET active=1,next_run_at=?,updated_at=? WHERE id=?",(next_at,stamp,aid))
                        else:db.execute("UPDATE automations SET active=0,updated_at=? WHERE id=?",(stamp,aid))
                        return 200,dict(db.execute("SELECT * FROM automations WHERE id=?",(aid,)).fetchone())
                    if method=="GET" and sub=="runs":return 200,[dict(r) for r in db.execute("SELECT r.*,t.title task_title,t.status task_status,t.error task_error FROM automation_runs r LEFT JOIN tasks t ON t.id=r.task_id WHERE r.automation_id=? ORDER BY r.scheduled_for DESC,r.attempt DESC LIMIT 100",(aid,))]
                    if method=="DELETE" and not sub:
                        if db.execute("SELECT 1 FROM automation_runs WHERE automation_id=? AND status='queued' LIMIT 1",(aid,)).fetchone():raise DomainError("Wait for or cancel the current scheduled task before deleting.",409)
                        db.execute("DELETE FROM automations WHERE id=?",(aid,));return 200,{"ok":True,"id":aid}
                if path=="/api/meetings/media":
                    if method=="GET":return 200,{"provider":"none","status":"unconfigured","audio_video_available":False,"transcription_available":False,"note":"No media transport is installed; meeting chat and records remain available."}
                if path=="/api/system/monitor":
                    if method=="GET":
                        health={"database":"healthy","worker":"unknown","scheduler":"unknown","ai":"unknown","task_counts":{},"recent_failures":[],"api_errors":[]}
                        try:
                            db.execute("SELECT 1").fetchone();health["database"]="healthy"
                            health["task_counts"]={r["status"]:r["n"] for r in db.execute("SELECT status,COUNT(*) n FROM tasks GROUP BY status")}
                            health["recent_failures"]=[dict(r) for r in db.execute("SELECT id,title,error,updated_at FROM tasks WHERE status='failed' ORDER BY updated_at DESC LIMIT 20")]
                            health["active_automations"]=db.execute("SELECT COUNT(*) FROM automations WHERE active=1").fetchone()[0]
                        except sqlite3.Error:health["database"]="unavailable"
                        return 200,health
        except DomainError as exc:return exc.status,{"error":str(exc)}
        except sqlite3.IntegrityError as exc:return 409,{"error":"The change conflicts with existing workspace records."}
        except (TypeError,ValueError) as exc:return 400,{"error":"Invalid field value."}
        return None
    return handle
