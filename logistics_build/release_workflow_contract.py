"""Reviewed workflow semantics for exact-attempt source publication recovery."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import hashlib
import json
import re

import yaml
from yaml.tokens import AliasToken, AnchorToken, DirectiveToken, TagToken


REQUIRED_SUCCESS_JOBS = ('evidence', 'package', 'publish')

# No job overrides its displayed name. The reusable gates must succeed or be
# satisfied by exact-source evidence, unless the owned tag explicitly bypasses them.
_HOSTED_SKIP = "needs.evidence.outputs['hosted-skip']"
_REVIEWED_JOBS = {
    'evidence': ((), None),
    'validate': (('evidence',), f"{_HOSTED_SKIP} != 'true' && needs.evidence.outputs.validate != 'true'"),
    'mobile-build': (('evidence',), f"{_HOSTED_SKIP} != 'true' && needs.evidence.outputs['mobile-build'] != 'true'"),
    'mobile-runtime': (('evidence',), f"{_HOSTED_SKIP} != 'true' && needs.evidence.outputs['mobile-runtime'] != 'true'"),
    'package': (('evidence', 'mobile-build', 'mobile-runtime', 'validate'), f"""
        always() && !cancelled() && needs.evidence.result == 'success' &&
        (({_HOSTED_SKIP} == 'true' &&
          needs.validate.result == 'skipped' && needs['mobile-build'].result == 'skipped' && needs['mobile-runtime'].result == 'skipped') ||
         ({_HOSTED_SKIP} != 'true' &&
          (needs.validate.result == 'success' || (needs.validate.result == 'skipped' && needs.evidence.outputs.validate == 'true')) &&
          (needs['mobile-build'].result == 'success' || (needs['mobile-build'].result == 'skipped' && needs.evidence.outputs['mobile-build'] == 'true')) &&
          (needs['mobile-runtime'].result == 'success' || (needs['mobile-runtime'].result == 'skipped' && needs.evidence.outputs['mobile-runtime'] == 'true'))))
    """),
    'publish': (('package',), """
        always() && !cancelled() && needs.package.result == 'success' &&
        github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')
    """),
}

# Pin the rest of the parsed workflow, including triggers, permissions, evidence
# outputs, reusable workflow calls and ordered steps. In particular, retry relies
# on the reviewed artifact actions, step names and successful preceding steps.
_REVIEWED_REMAINDER_SHA256 = '34e5d43fc226382203a254ff06e23cd90a9dcd2cd3830de2fdcf941e1f76eda3'
_REVIEW_REQUIRED = 'Release DAG changed; review its terminal publication witness before recovery.'
_CONDITION_TOKEN = re.compile(r"'(?:[^']|'')*'|[A-Za-z0-9_-]+|==|!=|&&|\|\||[^ \t\r\n]")


class _WorkflowLoader(yaml.SafeLoader):
    # Resolve the types used by the reviewed workflow. YAML 1.1 would treat the
    # Actions key `on` as a boolean and coerce values such as `off` and `012`.
    yaml_implicit_resolvers = {}

    def construct_mapping(self, node, deep=False):
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in mapping:
                raise ValueError('Workflow mappings require unique string keys.')
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


_WorkflowLoader.add_implicit_resolver('tag:yaml.org,2002:bool', re.compile(r'^(?:true|false)$'), 'tf')
_WorkflowLoader.add_implicit_resolver('tag:yaml.org,2002:int', re.compile(r'^(?:0|[1-9][0-9]*)$'), '0123456789')
_WorkflowLoader.add_implicit_resolver('tag:yaml.org,2002:null', re.compile(r'^(?:null)?$'), ['', 'n'])


def _remove_reviewed_graph(jobs):
    if not isinstance(jobs, dict) or jobs.keys() != _REVIEWED_JOBS.keys():
        raise ValueError('Release job IDs differ from the reviewed graph.')
    for job_id, (edges, condition) in _REVIEWED_JOBS.items():
        job = jobs[job_id]
        if not isinstance(job, dict) or 'name' in job:
            raise ValueError(f'Release job identity changed for {job_id}.')
        if ('needs' in job) != bool(edges) or ('if' in job) != (condition is not None):
            raise ValueError(f'Release job dependencies or condition changed for {job_id}.')
        actual_edges = job.pop('needs', [])
        if isinstance(actual_edges, str):
            actual_edges = [actual_edges]
        if (not isinstance(actual_edges, list) or any(not isinstance(edge, str) for edge in actual_edges)
                or sorted(actual_edges) != sorted(edges)):
            raise ValueError(f'Release job dependencies changed for {job_id}.')
        if condition is not None:
            actual_condition = job.pop('if')
            if (not isinstance(actual_condition, str)
                    or _CONDITION_TOKEN.findall(actual_condition) != _CONDITION_TOKEN.findall(condition)):
                raise ValueError(f'Release job condition changed for {job_id}.')


def _normalize_step_conditions(jobs):
    for job in jobs.values():
        steps = job.get('steps', [])
        if not isinstance(steps, list) or any(not isinstance(step, dict) for step in steps):
            raise ValueError('Release job steps must be an ordered list of mappings.')
        for step in steps:
            if 'if' in step:
                if not isinstance(step['if'], str):
                    raise ValueError('Release step conditions must be expressions.')
                step['if'] = _CONDITION_TOKEN.findall(step['if'])


def _remainder_digest(workflow):
    jobs = workflow.get('jobs')
    _remove_reviewed_graph(jobs)
    _normalize_step_conditions(jobs)
    canonical = json.dumps(workflow, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(canonical).hexdigest()


def verify_release_workflow(source):
    """Fail closed unless the captured YAML agrees with the reviewed contract."""
    try:
        if len(source) > 64 * 1024:
            raise ValueError('Release workflow exceeds its review bound.')
        source = source.decode('utf-8')
        if any(isinstance(token, (AliasToken, AnchorToken, DirectiveToken, TagToken)) for token in yaml.scan(source)):
            raise ValueError('Release workflow uses unsupported YAML features.')
        workflow = yaml.load(source, Loader=_WorkflowLoader)
        if not isinstance(workflow, dict) or _remainder_digest(workflow) != _REVIEWED_REMAINDER_SHA256:
            raise ValueError('Release workflow settings or steps differ from review.')
    except (ValueError, yaml.YAMLError, RecursionError) as error:
        raise ValueError(_REVIEW_REQUIRED) from error
