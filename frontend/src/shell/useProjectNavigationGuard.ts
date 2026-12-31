import { useCallback, useEffect, useRef, useState } from 'react';
import {
  activeSection, applyLeaveChoice, hasDirtyActiveSection, requestLeave, sectionKeyOf,
  type MaterialLeaveReason, type MaterialSectionKey,
} from '../features/story/material-editing/materialEditCoordinator';

/** Clean workspace changes stay synchronous. A project switch first checks
 * active material input and then any unsaved settings in the hidden panel. */
export function useProjectNavigationGuard(projectId: string, switchProject: (id: string) => void) {
  const inFlight = useRef<MaterialSectionKey | null>(null);
  const settingsDirty = useRef(false);
  const [settingsDiscardToken, setSettingsDiscardToken] = useState(0);
  const [pendingSwitch, setPendingSwitch] = useState<string | null>(null);
  const setSettingsDirty = useCallback((dirty: boolean) => { settingsDirty.current = dirty; }, []);

  useEffect(() => {
    setPendingSwitch(null);
    return () => {
      settingsDirty.current = false;
      inFlight.current = null;
    };
  }, [projectId]);

  const withMaterialGuard = useCallback((reason: MaterialLeaveReason, action: () => void) => {
    if (!hasDirtyActiveSection()) {
      action();
      return;
    }
    const section = activeSection();
    if (!section || section.projectId !== projectId || inFlight.current) return;
    inFlight.current = section;
    void (async () => {
      try {
        const choice = await requestLeave(reason);
        // applyLeaveChoice operates on the global active editor. Never apply a
        // previous editor's answer to whichever section happens to be open now.
        const current = activeSection();
        if (inFlight.current !== section || !current || sectionKeyOf(current) !== sectionKeyOf(section)) return;
        if (await applyLeaveChoice(choice) && inFlight.current === section) action();
      } finally {
        if (inFlight.current === section) inFlight.current = null;
      }
    })();
  }, [projectId]);

  const requestProjectSwitch = useCallback((next: string) => {
    if (next === projectId) return;
    withMaterialGuard('switch-project', () => {
      if (settingsDirty.current) setPendingSwitch(next);
      else switchProject(next);
    });
  }, [projectId, switchProject, withMaterialGuard]);

  function discardSettingsAndSwitch() {
    if (!pendingSwitch) return;
    setSettingsDiscardToken(token => token + 1);
    settingsDirty.current = false;
    setPendingSwitch(null);
    switchProject(pendingSwitch);
  }

  return {
    withMaterialGuard, requestProjectSwitch, pendingSwitch, settingsDiscardToken, setSettingsDirty,
    discardSettingsAndSwitch, cancelSwitch: () => setPendingSwitch(null),
  };
}
