"""
Tool registry — maps Action → tool function with Phase 9 execution verification.

Every executable action must go through a registered tool.
Raw transcript text never reaches this layer.

Phase 9 additions:
  - Structured ExecutionResult, VerificationResult, and ActionOutcome returned
  - Verification subsystem integration via friday.verification.verifier
  - ActionOutcome provides dict-indexing (__getitem__, get) for 100% backward compatibility
"""
import time
from typing import Optional

from friday.intent.models import Action, Intent
from friday.safety.permissions import check_permission, PermissionResult
from friday.utils.audit_logger import log_action
from friday.tools import apps, browser, files, system, memory, web

from friday.verification.models import (
    ExecutionStatus,
    ExecutionResult,
    VerificationStatus,
    VerificationResult,
    FinalStatus,
    ActionOutcome,
)
from friday.verification.verifier import verify_execution
from friday.verification.formatter import format_outcome
from friday.utils.logger import get_logger

logger = get_logger(__name__)


_RELEASE_TEST_WHITELIST: set[tuple[Action, str]] = {
    (Action.OPEN_APP, "chrome"),
    (Action.OPEN_WEBSITE, "youtube"),
    (Action.OPEN_FOLDER, "downloads"),
}


def execute(
    intent: Intent,
    dry_run: bool = True,
    allow_real_execution: bool = False,
    permissions: dict | None = None,
    release_test_mode: bool = False,
) -> ActionOutcome:
    """
    Execute the tool for the given intent, perform verification, and return ActionOutcome.

    Real execution requires ALL THREE gates:
      Gate 1: dry_run == False (or release_test_mode with whitelisted target)
      Gate 2: allow_real_execution == True (or release_test_mode with whitelisted target)
      Gate 3: permissions[action] == True AND permission policy != DENIED

    Returns:
        ActionOutcome containing intent, execution, verification, final_status, and user_message.
    """
    # Resolve permission config — None means "all enabled" for backward compat
    perms = permissions if permissions is not None else _DEFAULT_PERMISSIONS

    t0 = time.perf_counter()

    # --- Gate 3: Permission check ---
    perm_result = check_permission(intent, perms)

    if perm_result == PermissionResult.DENIED:
        exec_res = ExecutionResult(
            action=intent.action,
            target=intent.target,
            status=ExecutionStatus.BLOCKED,
            message=f"Action {intent.action.name}({intent.target!r}) is not permitted.",
            blocked=True,
            execution_latency_ms=0.0,
        )
        ver_res = VerificationResult(
            status=VerificationStatus.SKIPPED,
            message="Verification skipped because permission was denied.",
            verification_latency_ms=0.0,
        )
        outcome = ActionOutcome(
            intent=intent,
            execution=exec_res,
            verification=ver_res,
            final_status=FinalStatus.BLOCKED,
            user_message=exec_res.message,
        )
        log_action(
            action=intent.action.name,
            target=intent.target,
            permission="DENIED",
            confirmation="N/A",
            execution="BLOCKED",
            verification="SKIPPED",
            final_status="BLOCKED",
            result="BLOCKED",
            latency_ms=0.0,
        )
        return outcome

    # Determine dry-run mode vs real execution
    a = intent.action
    t = intent.target.lower().strip()

    if release_test_mode:
        # RELEASE_TEST_MODE permits real execution ONLY for harmless target whitelist
        is_whitelisted = (a, t) in _RELEASE_TEST_WHITELIST
        is_dry_run = not is_whitelisted
    else:
        is_dry_run = dry_run or (not allow_real_execution)

    confirmation = "CONFIRMED" if perm_result == PermissionResult.CONFIRM_REQUIRED else "N/A"
    execution_mode = "RELEASE_TEST_REAL" if (release_test_mode and not is_dry_run) else ("DRY_RUN" if is_dry_run else "REAL")

    # Tool Execution
    t_exec_0 = time.perf_counter()
    logger.info("[TOOL] Executing: %s(%r) [%s]", a.name, t, execution_mode)
    raw_result = _dispatch(a, t, is_dry_run, intent=intent)
    exec_latency = (time.perf_counter() - t_exec_0) * 1000

    exec_success = raw_result.get("success", False)
    logger.info("[TOOL] Finished: success=%s", exec_success)
    if a in (Action.SEARCH_WEB, Action.PLAY_VIDEO):
        res_items = (raw_result.get("results") or []) if isinstance(raw_result, dict) else []
        exec_status_tag = "SUCCESS" if (exec_success and res_items) else ("EMPTY" if exec_success else "FAILED")
        app_for_search = ((intent.arguments or {}).get("application", "")) if intent else ""
        logger.info(
            "[TOOL] name=%s query=%r application=%r status=%s results=%d",
            a.name, t, app_for_search, exec_status_tag, len(res_items),
        )
    exec_status = ExecutionStatus.SUCCESS if exec_success else ExecutionStatus.FAILED
    exec_msg = raw_result.get("message", "Done." if exec_success else "Execution failed.")
    exec_spoken = raw_result.get("spoken_message", "")

    exec_res = ExecutionResult(
        action=a,
        target=t,
        status=exec_status,
        message=exec_msg,
        blocked=raw_result.get("blocked", False),
        raw_tool_result=raw_result,
        execution_latency_ms=exec_latency,
        spoken_message=exec_spoken,
    )

    # Verification
    ver_res = verify_execution(intent, exec_res, is_dry_run=is_dry_run)

    # Formatter & Final Status
    final_status, user_msg, spoken_msg = format_outcome(intent, exec_res, ver_res, is_dry_run)

    outcome = ActionOutcome(
        intent=intent,
        execution=exec_res,
        verification=ver_res,
        final_status=final_status,
        user_message=user_msg,
        spoken_message=spoken_msg,
    )

    total_latency = (time.perf_counter() - t0) * 1000

    log_action(
        action=a.name,
        target=t,
        permission=perm_result.value.upper(),
        confirmation=confirmation,
        execution=execution_mode if exec_success else "FAILED",
        verification=ver_res.status.value,
        final_status=final_status.value,
        result="SUCCESS" if outcome.is_success else "FAILURE",
        latency_ms=total_latency,
    )

    return outcome


def _dispatch(action: Action, target: str, is_dry_run: bool, intent: Optional[Intent] = None) -> dict:
    """Pure dispatch table — no policy logic here."""
    if action == Action.OPEN_APP:
        return apps.open_app(target, dry_run=is_dry_run)

    if action == Action.CLOSE_APP:
        return apps.close_app(target, dry_run=is_dry_run)

    if action == Action.OPEN_WEBSITE:
        return browser.open_website(target, dry_run=is_dry_run)

    if action == Action.READ_WEBSITE:
        return browser.read_website(target, dry_run=is_dry_run)

    if action == Action.SEARCH_WEB:
        args = (intent.arguments if intent else {}) or {}
        return browser.search_web(
            target,
            application=args.get("application", ""),
            dry_run=is_dry_run,
        )

    if action == Action.WEB_SEARCH:
        args = (intent.arguments if intent else {}) or {}
        return web.web_search(
            target,
            max_results=int(args.get("max_results") or 5),
            dry_run=is_dry_run,
        )

    if action == Action.READ_PAGE:
        args = (intent.arguments if intent else {}) or {}
        return web.read_page(
            target,
            max_chars=int(args.get("max_chars") or 6000),
            timeout=float(args.get("timeout") or 15.0),
            dry_run=is_dry_run,
        )

    if action == Action.PLAY_VIDEO:
        return browser.play_youtube(target, dry_run=is_dry_run)

    if action == Action.GREETING:
        return {"success": True, "message": "Hello! How can I assist you today?", "spoken_message": "Hello! How can I assist you today?"}

    if action == Action.FIND_FILE:
        return files.find_file(target)         # read-only, no dry_run needed

    if action == Action.OPEN_FILE:
        return files.open_file(target, dry_run=is_dry_run)

    if action == Action.OPEN_FOLDER:
        return files.open_folder(target, dry_run=is_dry_run)

    if action == Action.GET_TIME:
        return system.get_time()               # read-only, no dry_run needed

    if action == Action.MINIMIZE_APP:
        from friday.tools import desktop
        return desktop.minimize_app(target, dry_run=is_dry_run)

    if action == Action.MAXIMIZE_APP:
        from friday.tools import desktop
        return desktop.maximize_app(target, dry_run=is_dry_run)

    if action == Action.TAKE_SCREENSHOT:
        from friday.tools import desktop
        return desktop.take_screenshot(target, dry_run=is_dry_run)

    if action == Action.REMEMBER:
        args = getattr(intent, "arguments", {}) or {}
        key_name = args.get("key_name")
        category = args.get("category", "general")
        return memory.remember(target, category=category, key_name=key_name, dry_run=is_dry_run)

    if action == Action.RECALL:
        return memory.recall(target)           # read-only, no dry_run needed

    if action == Action.FORGET:
        return memory.forget(target, dry_run=is_dry_run)

    if action == Action.SET_VOLUME:
        return system.set_volume(target, dry_run=is_dry_run)

    if action == Action.MUTE_AUDIO:
        return system.mute_audio(dry_run=is_dry_run)

    if action == Action.UNMUTE_AUDIO:
        return system.unmute_audio(dry_run=is_dry_run)

    if action == Action.PAUSE_MEDIA:
        return system.pause_media(dry_run=is_dry_run)

    if action == Action.SYSTEM_STOP:
        return {"success": True, "message": "Stopped.", "spoken_message": "Stopped."}

    if action == Action.SYSTEM_CANCEL:
        return {"success": True, "message": "Cancelled.", "spoken_message": "Cancelled."}

    if action == Action.IMAGE_GENERATION:
        from friday.tools import image_gen
        return image_gen.generate_image(target, dry_run=is_dry_run, intent=intent)

    return {"success": False, "message": f"No tool registered for action: {action.name}"}


# Backward-compat default: all actions enabled
_DEFAULT_PERMISSIONS: dict = {
    "open_app":     True,
    "close_app":    True,
    "open_folder":  True,
    "open_website": True,
    "read_website": True,
    "search_web":   True,
    "web_search":   True,
    "read_page":    True,
    "get_time":     True,
    "find_file":    True,
    "open_file":    True,
    "remember":     True,
    "recall":       True,
    "forget":       True,
    "set_volume":   True,
    "mute_audio":   True,
    "unmute_audio": True,
    "pause_media":  True,
    "play_video":   True,
    "greeting":     True,
    "system_stop":  True,
    "system_cancel": True,
    "system_help":  True,
    "system_repeat": True,
    "generate_image": True,
}
