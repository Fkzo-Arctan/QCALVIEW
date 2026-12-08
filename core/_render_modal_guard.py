


def run_modal_without_render(owner, dialog, dialog_exec, single_shot):



    old_depth = max(0, int(getattr(owner, '_render_suspend_count', 0) or 0))
    owner._render_suspend_count = old_depth + 1
    try:
        for timer in (getattr(owner, 'debounce', None),
                      getattr(owner, '_hq_render_timer', None)):
            if timer is not None:
                try:
                    timer.stop()
                except (RuntimeError, AttributeError):
                    pass
        scheduler = getattr(owner, 'render_scheduler', None)
        if scheduler is not None:
            for attr in ('debounce_timer', 'quality_restore_timer'):
                timer = getattr(scheduler, attr, None)
                if timer is not None:
                    try:
                        timer.stop()
                    except (RuntimeError, AttributeError):
                        pass
        return dialog_exec(dialog)
    finally:
        owner._render_suspend_count = old_depth
        if old_depth == 0:
            pending = bool(getattr(owner, '_render_resume_requested', False))
            owner._render_resume_requested = False
            if pending and not bool(getattr(owner, '_ui_initializing', False)):
                try:

                    single_shot(0, owner.render_preview)
                except (RuntimeError, AttributeError):


                    pass
