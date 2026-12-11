"""Exercise a disposable host state and source-extracted application fences."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch
from pictureframe import sync_interlock as gate

ROOT=Path(__file__).resolve().parents[1]


def extract(file, name, namespace, cls=None):
    body=ast.parse((ROOT/file).read_text()).body
    if cls:
        body=next(n.body for n in body if isinstance(n,ast.ClassDef) and n.name==cls)
    node=next(n for n in body if isinstance(n,ast.FunctionDef) and n.name==name)
    node.decorator_list=[]
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(file),'exec'),namespace)
    return namespace[name]


class InterlockTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name)/'gate'
        p=patch.object(gate,'_state_dir',return_value=self.state)
        p.start(); self.addCleanup(p.stop)

    def allowed(self):
        with gate.legacy_access() as allowed:
            return allowed

    def test_initial_state_allows_legacy(self):
        self.assertTrue(self.allowed())
        with gate.require_legacy():
            self.assertTrue(self.allowed())
        self.assertFalse((self.state/'blocked').exists())

    def test_block_persists_and_is_idempotent(self):
        gate.block_legacy(); before=(self.state/'blocked').stat()
        self.assertFalse(self.allowed())
        gate.block_legacy()
        self.assertEqual(before.st_ino,(self.state/'blocked').stat().st_ino)
        with self.assertRaises(gate.LegacySyncBlocked):
            with gate.require_legacy(): self.fail('legacy edit allowed')

    def test_exclusive_fence_blocks_shared_without_marker(self):
        with gate.exclusive_cutover():
            self.assertFalse(self.allowed())
        self.assertTrue(self.allowed())

    def test_active_legacy_prevents_persistent_block(self):
        with gate.legacy_access() as allowed:
            self.assertTrue(allowed)
            with self.assertRaises(gate.LegacySyncBlocked): gate.block_legacy()
            self.assertFalse((self.state/'blocked').exists())
        gate.block_legacy()
        self.assertFalse(self.allowed())

    def test_separate_process_fence_and_death(self):
        code='''from pathlib import Path
import sys,time
from pictureframe import sync_interlock as g
g._state_dir=lambda:Path(sys.argv[1])
with g.legacy_access() as allowed:
 print(allowed,flush=True)
 time.sleep(60)
'''
        env=dict(os.environ,PYTHONPATH=str(ROOT))
        child=subprocess.Popen([sys.executable,'-c',code,str(self.state)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
        try:
            self.assertEqual(child.stdout.readline().strip(),'True')
            with self.assertRaises(gate.LegacySyncBlocked): gate.block_legacy()
        finally:
            child.kill(); child.communicate(timeout=5)
        gate.block_legacy()
        result=subprocess.run([sys.executable,'-c',code.replace('time.sleep(60)','pass'),str(self.state)],env=env,capture_output=True,text=True,check=True,timeout=10)
        self.assertEqual(result.stdout.strip(),'False')

    def test_incomplete_marker_is_blocked(self):
        self.assertTrue(self.allowed()); (self.state/'blocked').touch()
        self.assertFalse(self.allowed())

    def test_remote_state_rejected_before_creation(self):
        with patch('pictureframe.sync_worker.filesystem_type',return_value='fuse.rclone'):
            with self.assertRaises(gate.LegacySyncBlocked): self.allowed()
        self.assertFalse(self.state.exists())

    def test_insecure_state_rejected(self):
        self.state.mkdir(mode=0o700)
        # Explicit permissions: mkdir mode is filtered by the installer umask.
        self.state.chmod(0o755)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o755)
        with self.assertRaises(gate.LegacySyncBlocked): self.allowed()

    def test_lock_symlink_rejected(self):
        self.state.mkdir(mode=0o700)
        target=Path(self.tmp.name)/'other'; target.touch()
        (self.state/'gate.lock').symlink_to(target)
        with self.assertRaises(OSError): self.allowed()

    def test_legacy_metadata_rejected_but_new_route_available(self):
        legacy=Mock(return_value='legacy'); new=Mock(return_value='new')
        ns=dict(_update_picture=legacy,_sync_metadata_edit=new,_run_locked=legacy)
        funcs={name:extract('picturesDB5.py',name,ns) for name in ('update_rotation','update_manual_rotation','update_show','keep_text_photo')}
        self.assertEqual(funcs['update_show']('x',1,False),'legacy')
        legacy.reset_mock(); gate.block_legacy()
        for name,args in [('update_rotation',(90,)),('update_manual_rotation',(90,False)),('update_show',(False,)),('keep_text_photo',())]:
            with self.assertRaises(gate.LegacySyncBlocked): funcs[name]('x',1,*args)
        legacy.assert_not_called()
        self.assertEqual(funcs['update_show']('x',1,False,sync_settings=object()),'new')
        new.assert_called_once()

    def test_legacy_transfer_entrypoints_blocked_before_io(self):
        gate.block_legacy()
        ns=dict(os=Mock(),logger=Mock(),IMPORT_DIR='/remote',HOSTNAME='host')
        self.assertIsNone(extract('picturesDB5.py','merge_db',ns)(Mock(),'remote'))
        self.assertIsNone(extract('picturesDB5.py','backup',ns,'Connection')(Mock()))
        self.assertIsNone(extract('picturesDB5.py','update_import_dbs',ns)('/remote',('.db',''),{}))
        with self.assertRaises(gate.LegacySyncBlocked): extract('picturesDB5.py','copy',ns)('a','b')
        self.assertEqual(ns['os'].mock_calls,[])

    def test_gui_legacy_import_export_blocked_before_io(self):
        gate.block_legacy(); db=Mock(); ns=dict(picturesDB5=db,os=Mock(),IMPORT_DIR='/remote',HOSTNAME='host',FRAME_DB='frame.db',logException=Mock())
        for name in ('importDB','exportDB'):
            self.assertIsNone(extract('picture-frame.py',name,ns,'Display')(Mock()))
        self.assertEqual(db.mock_calls,[])
        self.assertEqual(ns['os'].mock_calls,[])

    def test_queued_worker_rechecks_fence(self):
        # Substitute a thread that queues its target but does not start it yet.
        pending=[]
        class Delayed:
            def __init__(self,*,name,target,args): self.target=target
            def start(self): pending.append(self.target)
        class Threads:
            Thread=Delayed
            current_thread=staticmethod(threading.current_thread)
        glob=Mock(); ns=dict(logger=None,THREAD_QUIT=False,threading=Threads,_import_workers_lock=threading.Lock(),_import_workers=set(),glob=glob,os=os,log_exception=Mock())
        extract('picturesDB5.py','update_import_dbs',ns)('/remote',('.db',''),{})
        self.assertEqual(len(pending),1)
        gate.block_legacy(); pending[0]()
        glob.glob.assert_not_called()

    def test_installer_does_not_set_marker(self):
        self.assertFalse(self.state.exists())
        self.assertTrue(self.allowed())
        self.assertFalse((self.state/'blocked').exists())


    def test_directory_symlink_and_filesystem_change_rejected(self):
        target = Path(self.tmp.name)/'target'
        target.mkdir(mode=0o700)
        self.state.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(gate.LegacySyncBlocked, 'Unsafe legacy interlock'):
            self.allowed()
        self.state.unlink()
        with patch('pictureframe.sync_worker.filesystem_type', side_effect=['ext4', 'nfs']):
            with self.assertRaisesRegex(gate.LegacySyncBlocked, 'Unsafe legacy interlock'):
                self.allowed()
        self.assertFalse((self.state/'gate.lock').exists())

    def test_nonregular_lock_rejected_and_descriptor_closed(self):
        import stat
        from types import SimpleNamespace
        self.state.mkdir(mode=0o700)
        with patch.object(gate.os, 'fstat', return_value=SimpleNamespace(st_mode=stat.S_IFIFO)), \
                patch.object(gate.os, 'close', wraps=os.close) as close:
            with self.assertRaisesRegex(gate.LegacySyncBlocked, 'Invalid legacy lock'):
                with gate._lock(self.state, gate.fcntl.LOCK_SH):
                    self.fail('nonregular lock accepted')
            close.assert_called_once()
