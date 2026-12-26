"""Read the authoritative skill requirements and resolve installed skill sources."""
import hashlib
import json
from pathlib import Path
from workflow_data import WorkflowError


def load_catalog():
    path = Path(__file__).with_name('skill_requirements.json')
    value = json.loads(path.read_text(encoding='utf-8'))
    if value.get('schemaVersion') != 2 or not isinstance(value.get('skills'), list):
        raise WorkflowError('SKILL_CATALOG_INVALID', 'skills', 'schemaVersion=2 and skills', path, 'install current skill release')
    return value['skills']


def release_sources(scripts, version):
    """Find a complete release for the installer and references absent from a project runtime."""
    if scripts.name == 'scripts' and (scripts.parent / 'SKILL.md').is_file():
        return scripts.parent
    for agent in ('.agents', '.codex', '.claude'):
        root = Path.home() / agent / 'skills' / 'unattended-run'
        manifest = root / 'SKILL.md'
        if not manifest.is_file() or ('version: "' + version + '"') not in manifest.read_text(encoding='utf-8-sig'):
            continue
        if all((root / item).is_file() for item in ('scripts/run.js', 'scripts/install_project.py', 'references/stages.md')):
            return root
    return None


def discover_skills(handoff, names):
    roots = handoff.get('skillRoots')
    if roots is None:
        roots = [str(Path.home()/name) for name in ('.codex/skills', '.agents/skills', '.claude/skills')]
    if not isinstance(roots, list) or not roots or not all(isinstance(x, str) for x in roots):
        raise WorkflowError('SKILL_ROOTS_INVALID', 'skills', 'nonempty path array', 'handoff.skillRoots', 'record client skill roots')
    result = {}
    for name in sorted(set(names)):
        if not name or '/' in name or '\\' in name or name in ('.', '..'):
            raise WorkflowError('SKILL_NAME_INVALID', name, 'skill directory name', 'taskSkills', 'correct explicit skill name')
        candidates = [Path(root).expanduser()/name/'SKILL.md' for root in roots]
        # A bundled Codex plugin is installed as <plugin>/<version>/skills/<skill>.
        if ':' in name:
            plugin, _, leaf = name.partition(':')
            if plugin and leaf and leaf not in ('.', '..') and ':' not in leaf:
                for declared in roots:
                    folder = Path(declared).expanduser()
                    if folder.name == 'skills' and folder.parent.parent.name == plugin:
                        candidates.append(folder / leaf / 'SKILL.md')
        path = next((x for x in candidates if x.is_file()), None)
        if path is None:
            result[name] = {'status':'missing', 'searched':[str(x) for x in candidates]}
        else:
            result[name] = {'status':'available','path':path.resolve().as_posix(),
                            'version':hashlib.sha256(path.read_bytes()).hexdigest()}
    return result


def phase_skills(stage, handoff):
    """Resolve only this stage's declared requirements and report missing inputs explicitly."""
    catalog = [item for item in load_catalog() if stage in item['stages']]
    selected, disabled, diagnostics = [], [], []
    capabilities = handoff.get('capabilities')
    allowed_capabilities = {'frontend', 'backend', 'cli', 'desktop', 'docs', 'types', 'productJudgment'}
    capabilities_valid = (isinstance(capabilities, list) and bool(capabilities)
                          and all(isinstance(c, str) and c in allowed_capabilities for c in capabilities))
    for item in catalog:
        if item['condition'] == 'frontend':
            if not capabilities_valid:
                diagnostics.append({'status': 'blocked', 'subjectId': stage,
                                    'code': 'PROJECT_CAPABILITIES_REQUIRED', 'missing': 'explicit project capabilities',
                                    'source': '_run/presentation.json#handoff.capabilities',
                                    'retry': 'declare confirmed capabilities; rerun stage.py --prompt ' + stage})
                continue
            if not set(capabilities).intersection({'frontend', 'desktop'}):
                disabled.append({'id': item['id'], 'name': item['name'], 'status': 'disabled',
                                 'source': '_run/presentation.json#handoff.capabilities', 'value': capabilities})
                continue
        if item['condition'] == 'vibehub' and stage == 'S3' and capabilities_valid and not set(capabilities).intersection({'frontend', 'desktop'}):
            disabled.append({'id': item['id'], 'name': item['name'], 'status': 'disabled',
                             'source': '_run/presentation.json#handoff.capabilities', 'value': capabilities})
            continue
        selected.append(item)
    available = discover_skills(handoff, [item['name'] for item in selected])
    for item in selected:
        found = available.get(item['name'])
        if not isinstance(found, dict):
            found = {'status': 'missing'}
            available[item['name']] = found
        if not item.get('required'):
            found.setdefault('optional', True)
            if found.get('status') != 'available':
                found.setdefault('degraded', 'optional_skill_missing')
            continue
        if found.get('status') != 'available':
            diagnostics.append({'status': 'blocked', 'subjectId': stage, 'code': 'SKILL_DEPENDENCY_MISSING',
                                'missing': item['name'], 'source': found.get('searched', 'handoff.skillRoots'),
                                'retry': 'install declared skill; rerun stage.py --prompt ' + stage})
    return {'stage': stage, 'status': 'blocked' if diagnostics else 'pass', 'requirements': selected,
            'availability': available, 'disabled': disabled, 'diagnostics': diagnostics}
