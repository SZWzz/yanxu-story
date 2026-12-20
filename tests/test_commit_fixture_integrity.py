"""可提交清理版夹具（`docs/implementation/fixtures-for-commit/`）的完整性守卫。

作者对 #68 的追问（要点）：**"哈希不符但自带的 `original_sha256` 与 generator 都对"不是可信
证明**，要确认到底有没有**独立钉住的清理版哈希**或**确定性变换校验**，并且要有一个**有意义的
反例**：篡改清理版里的业务数据、留着 `_provenance` 不动，测试必须失败。

三道守卫各管各的问题：

1. **本文件下面那张表**：清理版每一个文件的 sha256，钉在 `tests/` 里，**不在被核的那棵树里**。
   这是唯一一道外部锚 —— 样本目录里的 `MANIFEST.json` 和各文件的 `_provenance` 都能与样本一起
   被改，它们只证明"自相一致"，不证明"没被动过"。
2. `scripts/prepare_commit_fixtures.py --check`：从**原件**重跑变换并逐字节比对 —— 确定性校验。
   原件不进版本库，所以这一道只在有原件的树上跑得动（下面那条用例写成显式 skip，不假装通过）。
3. `... --verify-pinned`：清理版与 `MANIFEST.json` 对账（不需要原件）。

第 1 道是本轮补的缺口：此前只有 2，而 3 当时还不存在（manifest 只记原件哈希，**没有**清理版
自己的哈希）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from child_process import run_python_child

REPO = Path(__file__).resolve().parents[1]
CLEANED = REPO / "docs/implementation/fixtures-for-commit"
ORIGINALS = REPO / "docs/implementation/fixtures"

_SPEC = importlib.util.spec_from_file_location(
    "prepare_commit_fixtures", REPO / "scripts/prepare_commit_fixtures.py")
FIX = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
sys.modules["prepare_commit_fixtures"] = FIX
_SPEC.loader.exec_module(FIX)

# The original captures are intentionally not committed. When they are present
# locally, derive the legacy checkout roots from their contents instead of
# hard-coding an author machine path in the public test suite.
if not FIX.LEGACY_REPO_ROOTS and ORIGINALS.is_dir():
    _legacy_roots: set[str] = set()
    for _original in ORIGINALS.rglob("*"):
        if not _original.is_file():
            continue
        try:
            _text = _original.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        _legacy_roots.update(re.findall(r"<VOLUME>/coding/[A-Za-z0-9_-]+", _text))
    FIX.LEGACY_REPO_ROOTS = tuple(sorted(_legacy_roots))

# 每个清理版文件的 sha256。**改样本就必须同时改这张表**，两笔改动落在同一个 diff 里，评审看得见；
# 不改进守卫就动不了任何一个字节（反例见 test_tampering_business_data_...）。
# 重新生成：`.venv/bin/python scripts/prepare_commit_fixtures.py` 之后跑
# `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q tests/test_commit_fixture_integrity.py`，
# 不符那条用例会把"实际值"印出来，照抄即可。
# `MANIFEST.json` 自己不进这张表：它是清单，由 `verify_cleaned_tree` 按内容核（每个文件都有条目、
# 条目与实际字节对得上），把它一起钉会变成自指。
PINNED_CLEANED_SHA256 = {
    'n09-installed-wheel.json': '68ad5296589ed6831e2e9ad5ea2fd5ccd02fa3c412942937cde879190858a338',
    'n09-load.json': 'fd998dc82e49a6999030634f11e634ea59478d487ca5086904a05ee61fe61960',
    'p01-history/_manifest.json': '1a00fabc46038bf5ab8b39a2c67d9fbaf2dbe4f9bdf36c821023b170e10ee591',
    'p01-history/collect_p01_history.py': '4f95b0cc87ea37ff64d17f468d67472982e646ce7d671effe43351d51e6ef187',
    'p01-history/probe_delta_events.py': 'd59342b9e47113c9b8c9e6ae62007d4d175d7570543fd9006654e2a918ad4941',
    'p01-history/scenario-approval-pending.json': '229346699e408d107094257d42bceac3fcdd5af9cccb492f4d9848ff3349608a',
    'p01-history/scenario-interaction-expired.json': '4005a3305cbdf49e9e211e9f29d68eb53ed0e91820761c068344e53b454b64ee',
    'p01-history/scenario-plain-answer.json': '379d699e5b22053634637bb2b0e66e1656caedae9622d051dbad8a3133fe5f49',
    'p01-history/scenario-provider-wire-approval.json': 'bbeec4ecb2fcf713d6e2df7cf6d397f650999a1d0516bb95c3d38b52b9639023',
    'p01-history/scenario-question-pending.json': 'd09a15c51c2a69dc76ffb42eb79a9adea6cc5e7aee322a4f174a5b34f693bf71',
    'p01-history/scenario-rejected-interaction.json': '46e1f4215f668ccc6f1bb2d0a70eb90e04a15196d63833a7dc8992e5a14656d5',
    'p01-perf/20260922-013021-requirements-venv.json': '1ae97f4e6c7aab8cbb22fb621ed5435378a4ecad3936de8d8aef8cc9060d4df9',
    'p01-perf/20260922-013041-project-venv.json': 'f6d32a059e94c1699d15d230db59df9111457e3d9acc67a281bb2925fb9ca415',
    'p01-perf/20260922-022034-p02-check.json': '1366ba0863dbe94e628b8f86207092acf0936d65a590f02f1838a0025ee1519e',
    'p01-perf/20260922-174227-p10-core.json': '107cd871a86d9bde8e85b3d96d361f057a814fad8c7186fdd0f41eba37acc955',
    'p01-perf/20260922-182034-p10-core-final.json': 'e231e73fdcc63effbe91b58a167ad9ed3ca8fbbdb2b91456fc269484755e46da',
    'p01-perf/p06-ab-core-event-offsets.json': 'f05481831b2c4025688264be6a970c62a1b36b1bfbafdd62c565bd0b2476e02f',
    'p01-perf/p06-ab-core-handover-quiet.json': '162660593011dd04d82cc0e951a5957b7cfee8650226bbeb12798e4654eaaf91',
    'p01-perf/p06-ab-core-handover-quiet2.json': '599a749d4dc4fe79e614ce620502561b98499453537ffc61e8b6a313a21c56c1',
    'p01-perf/p06-ab-core-handover-quiet3.json': '18993b61eb831a46d02a85cfc44292cbc2c3d338edca364daf4db46aa5ffea38',
    'p01-perf/p06-ab-core-handover-stageonly.json': '36cea2637ceb21cffee080f82de4cb6ec10fb563507ee53243a92b08bb4597c9',
    'p01-perf/p06-ab-core-handover.json': 'e6a5b3b4e1ab3d18b747fd4ba2a4a28011ffa1a4aaf6d9b4baae01fa21b3485f',
    'p01-perf/p06-ab-core-handover2-quiet2.json': '71f973e3bb5dacee4bb4711e3befd2bf8a1665e43bc245e69180c0b6f637908e',
    'p01-perf/p06-ab-core-handover6.json': 'a4e7ed3fa389204dbaed61be7c4c57f6f875113796f1f659e000acf18a0d128c',
    'p01-perf/p06-ab-core-load37.json': 'a6984f632b7470099f966d8ecd74e7f5c6827996965fa929a7df9249dfa9dbb5',
    'p01-perf/p06-ab-core-nodelay-quiet.json': '7b7cc174fe46454698210c1d0f3aa7a9c84d850cbb696f6eead5ca510d59ae4a',
    'p01-perf/p06-ab-core-nohandover-quiet2.json': '0cda34ffdcdd74456b2150008a8e40d3cd0362810841fc9d5b6dac06419721b1',
    'p01-perf/p06-ab-core-nohandover-quiet3.json': '344ee6cdecfebad7513fe9e5aa0f2f5cf1f6c234d6d2b5cdcb292dee2b13e8a0',
    'p01-perf/p06-ab-core-quiet.json': '9dddec8942f0f5e2939842b3972a15be106cd5ac9f7d88045701313c2b1a1c8d',
    'p01-perf/p06-ab-core-split.json': '024bf0cda7a16aeafad0a11a4ade460fb0ceac5cb5fd910734ea7cf9959bb991',
    'p01-perf/p06-ab-pre10-load37.json': 'c348d7913146b5ae64e1e9d97855be3da11fd595f5144e41c938f176ed3771c4',
    'p01-perf/p06-ab-pre10-quiet.json': '440b73f8ee60bd1deaf6c79a7ae47d099bdc827ae3a7d2408994ebf26bd7ca62',
    'p01-perf/p06-core-deltas0-before-delta-fix.json': 'db30003624fbc511efac49a378155606bfe4af515760e26b725e334908b3b736',
    'p01-perf/p06-core-handover-n104-load19.json': '9291a168e7d9527c90dc36daea691c6c7214bed9a675db3edf8c5d9a1e2119f3',
    'p01-perf/p06-core-handover-n104-quiet-repro-b.json': 'eda133c7da3736f1625e788b0265621ade93f0fa18fe941f4c86c6628ea15826',
    'p01-perf/p06-core-handover-n104-recheck-20260922.json': 'f840ebc1d6958732168a7e064c85c9d4d8953687e7ef480144be0e5e84b9a6fe',
    'p01-perf/p06-core-postfix-load222.json': '1e62772789aae57c785f85bc0f6b2ebd858fb8c8f4f8306bd8bf10e419b8dcd7',
    'p01-perf/p06-core-slowprovider.json': '2b05ac6d1c31daaba4457fa7185d5c4a6c5a581251ffb87e4d121c96d5a04dd2',
    'p01-perf/p06-guard-smoke.json': '0f37e6eba9d069096bcb500416060602ae8245ce7467d1b302e6aff696a62192',
    'p01-perf/p06-nodisconnect-probe.json': '532b70ad18b4b65ce8a7074cc3755ba5b8e57cf7c1973b83b4f1e678e46db8f0',
    'p01-perf/p06-quiet-gate-pass-smoke.json': '683d8014c3ccc268fa9e480060988117b2703859c3c79a51510e5ca5c33965cc',
    'p01-perf/p06-quiet-gate-smoke.json': '30a5c78d91f0524049392ea2963a4a11e886a2a9a5aa2ac640f54ce24e508a27',
    'p01-perf/p06-r57-windowA-budget-n104.json': 'a495eff4a4f407f0829d0b672fe720b8c50221067cef0500c20898b61940fa9d',
    'p01-perf/p06-r57-windowB-delivery-n104.json': '1517fbcd36c7345b2159b8e46fabc5e21d9776e4c1c993ee1a4628ef2cfce549',
    'p01-perf/p06-r57-windowB2-delivery-repro-n104.json': '37d496f5e09c4c61acecceda6a185043a08a5f07322c4cc6f874b611cb3a89cd',
    'p01-perf/p06-r57-windowC-delivery-repro-n104.json': 'c2e4a4226e12929fae5ea5ef788a88733521b68110bda79c2f8ebb1b5501cfe7',
    'p01-perf/p06-raw-reader-probe.json': '4bd025b5c3c22ec5ae8ae7cf9346418e8a64a4ff8546dbbc579954290d05435b',
    'p01-perf/p06-stream-baseline-venv.json': 'eebf8b1ce91deea5e7b01761d0c440204600844d6579acaded08d5744aa771a5',
    'p01-perf/p06-stream-baseline.json': 'a85df21ef009a963314a38b20c3d23af4cf2116c8f5c161d03e8f0ee98964160',
    'p01-perf/p10-install-start.json': '823d969dfdcc0f4be08d610b07c4f6bd287c28ac61af3f1b52dc28fa6281a3b2',
    'p01-perf/docs/implementation/fixtures/p01-perf/n10-p06-A-final-20260930.json': 'a47e0d5fc4b08f7d7aaf1ed7b86a6e70f36c360af18be7805909c48ff5be0154',
    'p01-perf/n09-p06-A-before-watermark-repeat.json': 'd62f6f46a0931c5ef2b68067b7dff5a1fb9204e849223bd99f96370090000046',
    'p01-perf/n09-p06-A-cursorfix-run1.json': '64dc7be88c467bf4a9febb5bb2e17a5a927916fd72c1e993e5fdf6ecc2a19080',
    'p01-perf/n09-p06-A-cursorfix.json': '82f641ffbc228475db19e77e36349e063c3e6f1f21c3616df81e592faa48ecc7',
    'p01-perf/n09-p06-A-watermark-optimized.json': '2aa1daee8393d976b3ebd38a6f5dd38c83f089fc4853f75f430e2481ef461976',
    'p01-perf/n09-p06-A.json': '51f19c2682221551beb5197e5bcfba985e91ac2e3350818490e3bd1aa097cad0',
    'p01-perf/n09-p06-B-before-streamctx.json': 'ac49f2c4826d2a1bc3c3f930932da2137c82712cc45421bb9cca59d3787abee5',
    'p01-perf/n09-p06-B-cursorfix.json': '38aedc0552713d64b586daae11882426a88862b93451295428f0bf1c782fb9c3',
    'p01-perf/n09-p06-B-streamctx-noisy.json': 'd288e00f1b27c28ab1f2c6a8d84a80f62e4c8d97849c9fd07d37d8e4e24d2b3f',
    'p01-perf/n10-p06-A-final-serial-20260930.json': '003d88d817743c957f352e87a2b36955f393bf14f44d5a94b16cd8fef53307a9',
    'p01-perf/n10-p06-A-final-serial-repeat1-20260930.json': '363e7bd94449544dfb5995378ede4a38e1244cf551bb7c59f6e0b9e52e76bcd9',
    'p01-perf/n10-p06-A-final-batched-start-events-20260930.json': 'eb1cad1e12114eb1fae3bb1857a0b459072f607cc90eddf543ad8891e3e2551f',
    'p01-perf/n10-p06-A-final-batched-start-events-repeat1-20260930.json': '618ef8308fdfc78787b06dadf774a43b07bc41b729dd44e0d466052ac5be47ef',
    'p01-perf/n10-p06-A-final-context-reuse-20260930.json': '7920a1d8d8c05ff7b5413c94db758b471dc7b157688b239a6b097c5d7dcc3460',
    'p01-perf/n10-p06-A-final-empty-search-20260930.json': '1158b32a7c7c750dc63c8a1f837f9bd7d80656429b44d522f200751809cbb773',
    'p01-perf/n10-p06-A-final-empty-search-retry1-20260930.json': '49edc9672bb7940bd4ab1c697c033624020ecc809abfc2621ad0edf31bc78a3c',
    'p01-perf/n10-p06-A-final-memory-headroom-20260930.json': '2498f26be575102dbefc1ea9b335021c2fcc81bb6a80443f1645853d4a4f4bcc',
    'p01-perf/n10-p06-A-final-memory-headroom-repeat1-20260930.json': '3d1f735a8d84e122ca5ee28271856e43792c31a3dd2f6e0adcc25c91e8059726',
    'p01-perf/n10-p06-A-final-no-reader-fastpath-20260930.json': '2e439cf4f92ab025f43ecdab2bada4fd369718f624c9760c3b81fc71d1330d9c',
    'p01-perf/n10-p06-A-final-no-reader-fastpath-repeat1-20260930.json': '16b5e6a3f53dc63ef84409208eba964b1c60468a214b5db86999298fb205d3d7',
    'p01-perf/n10-p06-A-streaming-20260930.json': 'd03531717c07701d800af65257add578eec0cc6b51066f3c286362ce9781b913',
    'p01-perf/n10-p06-A-streaming-repeat1-20260930.json': 'e5bbd681e3f26baa8a1d5e535564ced0dfa334d17baa595c3e17d9c13c493c8c',
    'p01-perf/n10-p06-B-final-batched-start-events-20260930.json': '8863e057da6a17776b82618e484cc5434dbdfcb012cbda8b9c6ab07be0826d38',
    'p01-perf/n10-p06-B-final-serial-20260930.json': 'e144cec4ea63e8c5a884ebbf1c29b1faab45c7b81799932aac3ac6024c5d76ba',
    'p01-perf/n10-p06-B-streaming-20260930.json': '6dac5463a3b142f893029dfdadabe1f598e83cb20bf85e1e1251fabbc09d906e',
    'p01-perf/r-review-deliveryB-20260929.json': '898362e73801421954cebbacc8265c8adf90b90774e566c5f138fccf5e2cb828',
    'p01-perf/r-review-formalA-20260929.json': '6061839926a89890df44aec4bcde96cde940003833f2aee4f4f117af99e07af8',
    'p01-perf/r-review-formalA-retry1-20260929.json': 'fdb5edbd6fe282462b7e984a94ef2cf6131c926b177c94b7923e13fdce7a6388',
    'p01-perf/r09-ab-random-current1-20260929.json': 'e3c55aa13cad4a812a7241828b948b31523d2cf8b51f74af67c531e24cfd72c0',
    'p01-perf/r09-ab-random-current2-20260929.json': '76449ab6fe0ff9d7762c412e7148134224c80e65f7678f80404705a310604f58',
    'p01-perf/r09-after-batching-current-formalA-20260929.json': '23c340ea776664cde7d682c9841a54252b338b6cee23af9a3520e99d22cf7dc0',
    'p01-perf/r09-after-coalesced-wake-current-formalA-20260929.json': 'e6adc1b9613c46483b34dc511a29f836a7e0412dec8d60c0789d378a9a88ac74',
    'p01-perf/r09-after-connection-scope-20260929.json': 'b45621f07d17522647d0bf87e1a5dd530ff04fd6d8d78b9efc5b1c6cace7d9f6',
    'p01-perf/r09-after-prepare-scope-current-deliveryB-20260929.json': 'e8d675760d6b554ed4fa6bd7eab8b5df6e058aa4586ffb20a536a545ceef7381',
    'p01-perf/r09-after-prepare-scope-current-formalA-20260929.json': 'efb0f97efcbe80722c9e0e88baac3e891b36872a9af517f3d436c41378aca147',
    'p01-perf/r09-after-provider-coalescing-tool-schema-current-formalA-20260929.json': '46fa1b2611ca7e945b57cf612d121ddf9ccc758677462fc3f9d0d5d1991bd4de',
    'p01-perf/r09-after-scope-current-formalA-20260929.json': 'df3c522fe4facb6cddc5e49288cad51b85a533e396cf14230386996e15907e54',
    'p01-perf/r09-after-scope-current2-short-20260929.json': 'a1b30f342867a3149c992660a2cca814b379971fed17f8191c6062a794a31199',
    'p01-perf/r09-after-store-scope-current-deliveryB-20260929.json': '2aecb9554083781235f9be987364bfff0a2f6b43d30219448ec9907d37d81f89',
    'p01-perf/r09-after-store-scope-current-formalA-20260929.json': 'a64470825347be9b3ee4f40a9db05081e2c4b5fa943956e77bfb38ae355a8477',
    'p01-perf/r09-after-store-scope-current-formalA-repeat1-20260929.json': 'a3095fbe73fe7bfa14935a2aa8751df7a8520850bcc5f422fd323ba78888ba77',
    'p01-perf/r09-after-store-scope-current-formalA-repeat2-20260929.json': '405c4582844967aead42d9ad9bd26a5993209231edf2ef365f1f61a56d226a62',
    'p01-perf/r09-after-tool-diff-cache-current-formalA-20260929.json': 'fdfc0e547c6fa49deca9aae22225f82a4eccb9e51c9877ba3ed48313b5ec9059',
    'p01-perf/r09-after-tool-schema-cache-current-formalA-20260929.json': '28b0f549f8b78366b530b54322170b0c42ecdd2eda5f2e7734194c6ef9030670',
    'p01-perf/r09-agent-legacy-read-current-20260929.json': '60b89ac7adb636366d13ac08b7735478057dfb2c342bd85b95c2299f00f0884f',
    'p01-perf/r09-agent-legacy-read-old-20260929.json': 'fc9792f8bc88c1c31ed6f70335913e29e7f919125bdfe572b4665699f76fcfc4',
    'p01-perf/r09-base-context-on-current-20260929.json': '20f62bc9ac09835baa5f5ee4e9c63fb8d8236c075c546bbed071c077e1000a58',
    'p01-perf/r09-bypass-runtime-binding-diagnostic-20260929.json': 'f5de135505dcac8e26254f2d1b22c2b403740a00f9794ff91c0d5ca009442de7',
    'p01-perf/r09-cprofile-current-20260929.json': '857119f26451d4155a787166f0b8675400e6664a680abca4f18e03e0e605b918',
    'p01-perf/r09-final-deliveryB-20260929.json': 'f7a4fb8ea0955caedc2d4b0ce33a56df9b6dc63c41c93f79df865dff8480fb89',
    'p01-perf/r09-final-formalA-20260929.json': 'fbc1abd2fb3750b73127c2f6f957e0a914507d541cd7e49253ab54a983f4fcf0',
    'p01-perf/r09-final-r01-current-20260929.json': '5176d51499ddf5976761bd7ec719844c04bf947773cd67b62a979c9e385c17fe',
    'p01-perf/r09-final-r01-fixed-20260929.json': '54444d58b6e24337e6913a3c5086789f62cbbdf5b6f80847cd1e1e1c8e607588',
    'p01-perf/r09-fixed-formalA-20260929.json': '969c89e5818056c50de14702149d982d3d379508925071df5c51fb41ee256e78',
    'p01-perf/r09-inline-schedule-diagnostic-20260929.json': '8df44014f4672dbaa27d0d906a9aa8523ed38d1cbe09b0a13bc4306199c23b0c',
    'p01-perf/r09-no-index-warmup-diagnostic-20260929.json': '2e08b38ea0d9f1a03ae209ae0f8b68fcd3a07a511924aef9d0d65a5c255a0b92',
    'p01-perf/r09-paired-context-current-20260929.json': 'f394b460b3a8a19c4e5160d3c14a209b01aef091d20675512f3d1a15e615e0fc',
    'p01-perf/r09-pre-refactor-agent-path-diagnostic-20260929.json': '60e464ac85510457f3c5a0248d1d14146359f79ecc705f2a22965f7f67c9c02c',
    'p01-perf/r09-profile-current-20260929.json': '8099866558fcc247b5e23bc5f6ad463e83d9e808646289bad5737b8888213d84',
    'p01-perf/r09-profile-current2-20260929.json': 'baeb2123cfbe71485acebc45fd42f1c86b0fa4e14b93afaf0fc9e8be08359081',
    'p01-perf/r09-profile-current3-20260929.json': '6eec8599c1731bb526eacb75ceca4f47ffee8925192486f6827cc92b67d10329',
    'p01-perf/r09-profile-current4-20260929.json': '18afd1a9e99bea1a52deaba977d0fc9237a2c5a7ff92d89de3b4454f08d5df6d',
    'p01-perf/r09-windowA-budget-20260929.json': 'a9b175c05ef29732a160de992a3530882ebfe15327214c0a39d57ddb9704545e',
    'p01-perf/r09-windowA-budget-retry1-20260929.json': 'd2a78ad6ce144b29ae3c913bde7f68ddfb4be1e7505c9b4adbac39ccdf7ebeb4',
    'p01-perf/r09-windowA-budget-retry2-20260929.json': '0dc63ebb2776f9c0f7262fb517ef389ec37a1db820cd07bb35f39e73e0c55918',
    'p01-perf/r09-windowB-delivery-20260929.json': '03f0cd1c905acfbbc1c41023d731f0063614d883ed35bbddbc6447dd12badd20',
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pin_problems(root: Path, pinned: dict[str, str]) -> list[str]:
    """按那张钉版表核一棵树：内容改了、文件少了、多出来没钉的文件，都算问题。"""
    problems: list[str] = []
    for rel, want in sorted(pinned.items()):
        target = root / rel
        if not target.is_file():
            problems.append(f"{rel}：钉过，树里却没有")
            continue
        got = _sha256(target)
        if got != want:
            problems.append(f"{rel}：字节变了（实际 {got}，钉的 {want}）")
    unpinned = sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                      if p.is_file() and p.name != "MANIFEST.json"
                      and p.relative_to(root).as_posix() not in pinned)
    problems.extend(f"{rel}：树里多出来的文件，没钉版" for rel in unpinned)
    return problems


def test_every_cleaned_fixture_is_pinned_by_this_guard():
    """清理版每一个文件都得被这张表钉住 —— 表漏一个，那个文件就等于没有外部锚。"""
    on_disk = sorted(p.relative_to(CLEANED).as_posix() for p in CLEANED.rglob("*")
                     if p.is_file() and p.name != "MANIFEST.json")
    assert PINNED_CLEANED_SHA256, "钉子表是空的：这条用例就成了自己骗自己"
    assert set(on_disk) == set(PINNED_CLEANED_SHA256), (
        f"树里 {len(on_disk)} 个文件 / 表里 {len(PINNED_CLEANED_SHA256)} 个。"
        f"只在树里：{sorted(set(on_disk) - set(PINNED_CLEANED_SHA256))[:5]}；"
        f"只在表里：{sorted(set(PINNED_CLEANED_SHA256) - set(on_disk))[:5]}")
    assert _pin_problems(CLEANED, PINNED_CLEANED_SHA256) == []


def test_the_pinned_bytes_arrive_as_lf_on_every_platform():
    """钉子记的是仓库里的 blob（LF）。Git for Windows 的 system 配置带 `core.autocrlf=true`，
    检出时会把 LF 翻成 CRLF —— 那时本机 48 个文件**全部**报"字节变了"，一条真缺陷都读不出来。
    `.gitattributes` 里 `docs/implementation/fixtures-for-commit/** eol=lf` 关掉这条转换；
    这一条是它还生效的证据，也是下次有人手改那行时唯一的哨兵。"""
    crlf = [path.relative_to(CLEANED).as_posix() for path in sorted(CLEANED.rglob("*"))
            if path.is_file() and b"\r\n" in path.read_bytes()]
    assert crlf == [], (f"这些证据文件在本机带着 CRLF，逐字节钉子必然核不过：{crlf[:5]}"
                        "（检查 .gitattributes 的 eol=lf 是否还在）")


def test_manifest_and_the_external_pin_agree():
    """manifest 记的清理版哈希要与外部钉子一致 —— 不然"改样本 + 改 manifest"就自圆其说了。"""
    entries = json.loads((CLEANED / "MANIFEST.json").read_text(encoding="utf-8"))["files"]
    assert set(entries) == set(PINNED_CLEANED_SHA256), (
        f"仅 manifest 有：{sorted(set(entries) - set(PINNED_CLEANED_SHA256))}；"
        f"仅表有：{sorted(set(PINNED_CLEANED_SHA256) - set(entries))}")
    mismatched = {rel: info.get("cleaned_sha256") for rel, info in entries.items()
                  if info.get("cleaned_sha256") != PINNED_CLEANED_SHA256[rel]}
    assert not mismatched, f"manifest 与钉子表对不上的文件：{mismatched}"


def test_cleaned_tree_passes_its_own_no_original_self_check():
    """`--verify-pinned` 那条路（不需要原件）必须也是绿的 —— 干净检出里只剩它可跑。"""
    assert FIX.verify_cleaned_tree(CLEANED) == []


def test_tampering_business_data_without_touching_provenance_is_caught(tmp_path):
    """#68 要的反例：改业务字段、`_provenance` 一个字都不动 —— 必须失败，并且点得出是哪个文件。"""
    copied = tmp_path / "fixtures-for-commit"
    shutil.copytree(CLEANED, copied)
    rel = "p01-history/scenario-approval-pending.json"
    victim = copied / rel
    original = json.loads((CLEANED / rel).read_text(encoding="utf-8"))
    data = json.loads(victim.read_text(encoding="utf-8"))
    assert data["final_status"] == "succeeded", "反例得改一个真的业务字段，不是随手造的键"
    data["final_status"] = "failed"                       # ← 业务数据被改
    victim.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    tampered = json.loads(victim.read_text(encoding="utf-8"))
    assert tampered["_provenance"] == original["_provenance"], "反例前提：_provenance 保持原样"
    problems = _pin_problems(copied, PINNED_CLEANED_SHA256)
    assert problems and all(rel in p for p in problems), problems
    # 而"自带的原件哈希 + generator 都对"这种自证，此刻仍然全绿：它不是证明
    provenance = tampered["_provenance"]
    assert provenance["generator"] == "scripts/prepare_commit_fixtures.py"
    assert provenance["original_sha256"] == original["_provenance"]["original_sha256"]


def test_in_tree_manifest_cannot_anchor_the_cleaned_bytes(tmp_path):
    """把样本和它自己的 manifest 一起改，`verify_cleaned_tree` 会放行 —— 这就是必须有外部钉子的理由。

    这条不是验收，是把上一轮那个错法（"manifest 说一致就是一致"）写成可执行的边界。
    """
    copied = tmp_path / "fixtures-for-commit"
    shutil.copytree(CLEANED, copied)
    rel = "p01-history/scenario-plain-answer.json"
    victim = copied / rel
    data = json.loads(victim.read_text(encoding="utf-8"))
    data["final_status"] = "tampered"
    victim.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest_path = copied / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][rel]["cleaned_sha256"] = _sha256(victim)      # 清单跟着改成自洽
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    assert FIX.verify_cleaned_tree(copied) == [], "目录内自核对这种串改是瞎的（这条断言就是它的边界）"
    assert _pin_problems(copied, PINNED_CLEANED_SHA256), "外部钉子要抓到同一件事"


def _walk_strings(path: Path):
    if path.suffix != ".json":
        return
    try:
        node = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            for key, value in current.items():
                if isinstance(value, str):
                    yield key, value
                if isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(current, list):
            stack.extend(item for item in current if isinstance(item, (dict, list)))


def test_cleaned_copies_carry_no_machine_paths_or_raw_lease_tokens():
    """脱敏真的做完了吗：清理版里不该再有本机路径，也不该再有没被映射掉的租约串。"""
    home = str(Path.home())
    offenders: list[str] = []
    for path in (p for p in CLEANED.rglob("*") if p.is_file()):
        text = path.read_text(encoding="utf-8", errors="replace")
        hits = [needle for needle in (home, str(REPO), "/var/folders/", "/private/var/folders/") if needle in text]
        hits.extend(f"未映射的 {key}" for key, value in _walk_strings(path)
                    if key == "lease_token" and not value.startswith("lease-"))
        if hits:
            offenders.append(f"{path.relative_to(CLEANED)}: {sorted(set(hits))[:3]}")
    assert not offenders, "清理版仍带机器痕迹：" + "；".join(offenders[:5])


def test_project_root_paths_are_replaced_in_cleaned_fixture_strings():
    value = f"interpreter={FIX.REPO / '.venv/bin/python'}"

    cleaned, hits = FIX._pathify(value)

    assert cleaned == "interpreter=<REPO>/.venv/bin/python"
    assert hits == 1


def test_the_transform_is_deterministic_from_the_originals():
    """确定性变换校验：**只在原件还在的树上**跑（原件不进版本库）。

    这一道回答"清理版是不是原件确定地产出来的"，与"没被动过"不是同一件事。
    """
    if not ORIGINALS.is_dir():
        pytest.skip("原件 docs/implementation/fixtures/ 不在这棵树里：确定性校验只能在生成侧跑，"
                    "干净检出请核 PINNED_CLEANED_SHA256 与 --verify-pinned")
    mismatched_originals: list[str] = []
    for source in sorted(p for p in ORIGINALS.rglob("*") if p.is_file()):
        rel = source.relative_to(ORIGINALS).as_posix()
        # 采集脚本的第二次落盘（原件树里套一层 docs/implementation/fixtures/）不是输入，
        # 清单里也没有它们的清理版；跳过前缀由变换脚本自己声明，两边不各写一份。
        if rel.startswith(FIX.IGNORED_ORIGINAL_PREFIXES):
            continue
        target = CLEANED / rel
        assert target.is_file(), f"原件 {rel} 没有对应的清理版"
        raw = source.read_bytes()
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            assert target.read_bytes() == raw, f"{rel}：非 JSON 文件被改过"
            continue
        counters = {"lease_token": 0, "machine_path": 0}
        cleaned = FIX._clean(data, counters)
        on_disk = json.loads(target.read_text(encoding="utf-8"))
        provenance = on_disk.get("_provenance") or {}
        if provenance.get("original_sha256") != hashlib.sha256(raw).hexdigest():
            # Ignored local captures can be newer than the committed sanitized
            # evidence. They are not the original bytes named by this copy's
            # provenance, so they cannot serve as deterministic-transform input.
            mismatched_originals.append(rel)
            continue
        provenance = on_disk.pop("_provenance")
        # 这里比的是解析后的对象（`--check` 比的是字节）：本条要证的是"变换重跑一遍同结果"，
        # 排版差异不该冒充成内容差异 —— 排版的账由上面那张钉子表负责。
        assert on_disk == cleaned, f"{rel}：重新变换的结果与落盘不符"
        assert provenance["original_sha256"] == hashlib.sha256(raw).hexdigest(), rel
        assert provenance["transforms"] == counters, rel
    if mismatched_originals:
        pytest.skip(
            "本机忽略的原始采集与提交清理副本的 provenance 不同，无法把它们当同一输入重跑："
            + ", ".join(mismatched_originals)
        )


def test_history_consumers_default_to_the_committed_copy():
    """两个消费者的**默认**夹具目录必须是会进版本库的那一份。

    这条是本轮在干净导出目录里实测出来的：默认原本指向原件 `fixtures/p01-history`，
    而原件不入册 —— 于是本地全绿、clone 里 15 条 `FileNotFoundError`。指回原件只要一行，
    所以钉在这里。
    """
    forbidden = '"docs" / "implementation" / "fixtures" / "p01-history"'
    for rel in ("tests/agent_runtime/test_history_codec.py", "tests/agent_runtime/test_history_store.py"):
        source = (REPO / rel).read_text(encoding="utf-8")
        assert forbidden not in source, f"{rel} 的默认又指回未入册的原件目录"
        assert '"fixtures-for-commit" / "p01-history"' in source, f"{rel} 没写清默认可提交副本"


def test_the_provenance_fallback_rejects_a_wrong_original_digest(tmp_path):
    """`test_history_codec` 那处"哈希不符就改核 `_provenance`"的放宽，必须有边界。

    反例：一份清理版副本，`_provenance.original_sha256` 被换成另一个哈希 —— 消费者那套
    必须红。放宽只朝"证明它确实是那份原件的派生件"这一个方向开，不是"少核一遍"。
    """
    copied = tmp_path / "p01-history"
    shutil.copytree(CLEANED / "p01-history", copied)
    victim = copied / "scenario-plain-answer.json"
    data = json.loads(victim.read_text(encoding="utf-8"))
    data["_provenance"]["original_sha256"] = "0" * 64        # 声称来自另一份原件
    victim.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    done = run_python_child(["-m", "pytest", "-q", "-k", "fixture",
                             "tests/agent_runtime/test_history_codec.py"], cwd=REPO,
                             extra_env={"STORYIDE_FIXTURE_DIR": str(copied),
                                        "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode != 0, "provenance 被换掉还能过 —— 那处放宽就是没牙的"
    assert "original_sha256" in done.stdout, done.stdout[-800:]


def test_history_regression_reads_the_cleaned_copies_without_any_env_override():
    """脱敏不许削弱原有历史回归测试：**不设任何环境变量**，默认路径就得读到清理版并跑绿。

    作者对 item 3 的原话要点：干净检出里不许依赖临时 env 才能找到样本。
    """
    # 这一条的前提就是「不设 STORYIDE_FIXTURE_DIR」，所以在继承来的环境里显式删掉它
    done = run_python_child(["-m", "pytest", "-q",
                             "tests/agent_runtime/test_history_codec.py",
                             "tests/agent_runtime/test_history_store.py"], cwd=REPO,
                             env={k: v for k, v in os.environ.items()
                                  if k not in {"STORYIDE_FIXTURE_DIR", "PYTHONUTF8", "PYTHONIOENCODING"}})
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-800:]
    # 场景真的被跑到，而不是"夹具目录空了 → 参数化成 0 条 → 绿色空转"
    passed = re.search(r"(\d+) passed", done.stdout)
    assert passed is not None, f"Summary 里没有通过数，等于没跑到东西：\n{done.stdout[:600]}"
    assert int(passed.group(1)) >= 40, (
        f"只跑过 {passed.group(1)} 条：清理版大概没被读到\n{done.stdout[:600]}")
