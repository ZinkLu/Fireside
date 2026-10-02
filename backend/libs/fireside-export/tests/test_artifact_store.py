"""LocalArtifactStore：tmp + rename、拒绝 .. 与绝对路径。"""

from __future__ import annotations

import pytest
from fireside_kernel.errors import ValidationError
from fireside_store.files.artifacts import LocalArtifactStore


async def test_put_open_size(tmp_path):
    st = LocalArtifactStore(tmp_path)
    ref = st.put("exp_1", "a.json", b"{}", "application/json")
    assert ref == "exp_1/a.json" and st.exists(ref) and st.size(ref) == 2 and st.read(ref) == b"{}"
    with st.open(ref) as fh:
        assert fh.read() == b"{}"
    assert not [p for p in (tmp_path / "exp_1").iterdir() if p.name.startswith(".tmp-")]
    st.put("exp_1", "a.json", b"[1]")
    assert st.read(ref) == b"[1]"


@pytest.mark.parametrize(
    "job,name", [("..", "x"), ("exp_1", ".."), ("exp_1", "../x"), ("/etc", "passwd"), ("exp_1", "/abs"), ("a/b", "c")]
)
async def test_rejects_escape(tmp_path, job, name):
    st = LocalArtifactStore(tmp_path)
    with pytest.raises(ValidationError):
        st.put(job, name, b"x")


@pytest.mark.parametrize("ref", ["../x/y", "/etc/passwd", "exp_1/../../x", "a/b/c", ""])
async def test_rejects_bad_refs(tmp_path, ref):
    st = LocalArtifactStore(tmp_path)
    with pytest.raises(ValidationError):
        st.path(ref)
    assert not st.exists(ref)
