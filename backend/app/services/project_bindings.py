"""One local directory per project. A resemblance never proves identity."""

from collections import defaultdict

from sqlalchemy import select

from app.core.errors import AppError
from app.models.library import Project
from app.models.project_index import ProjectBinding
from app.services.research import normalized


def bind(db, project, seen):
    owner = project.owner_id
    previous = db.scalar(select(ProjectBinding).filter_by(owner_id=owner, identity=seen.identity))
    if previous:
        if previous.project_id != project.id:
            raise AppError("project_duplicate", "这个文件夹已关联其他项目，请打开原项目。", 409)
        previous.shape = seen.shape
        return
    linked = db.scalar(select(ProjectBinding).filter_by(owner_id=owner, project_id=project.id))
    if linked:
        raise AppError("project_bound", "该项目已绑定其他文件夹。请先核对原项目。", 409)
    db.add(
        ProjectBinding(owner_id=owner, project_id=project.id, identity=seen.identity, shape=seen.shape)
    )
    db.flush()


class Matches:
    def __init__(self, db, owner):
        self.names = defaultdict(set)
        self.shapes = defaultdict(set)
        self.identities = {}
        for key, name in db.execute(select(Project.id, Project.name).where(Project.owner_id == owner)):
            self.names[normalized(name)].add(key)
        for row in db.scalars(select(ProjectBinding).filter_by(owner_id=owner)):
            self.identities[row.identity] = row.project_id
            if row.shape:
                self.shapes[row.shape].add(row.project_id)

    def possible(self, item):
        return sorted(self.names[normalized(item.name)] | self.shapes[item.shape])
