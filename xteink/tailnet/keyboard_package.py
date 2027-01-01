"""BookSync's pinned-SDK touch clock and incremental keyboard hooks.

Release durations are conservative when controller polling has a gap; see
xteink/test/keyboard-latency-1166.md.
"""
from pathlib import Path


def replace_once(source, old, new):
    if new in source:
        return source
    if source.count(old) != 1:
        raise RuntimeError('Pinned SDK keyboard/input anchor changed')
    return source.replace(old, new, 1)


def patch(root):
    root = Path(root) / 'freeink-sdk/libs'
    # FreeInkUI's umbrella header includes list(), including in keyboard-only
    # translation units. Keep both conditional operands in the hit mask's type
    # so GCC's -Wextra checks the same production headers as the firmware build.
    path = root / 'ui/FreeInkUI/include/components/lists/list.h'
    source = replace_once(path.read_text(),
        'partial ? InputTouch : props.inputMask',
        'partial ? static_cast<uint16_t>(InputTouch) : props.inputMask')
    if path.read_text() != source:
        path.write_text(source)

    path = root / 'hardware/InputManager/src/InputManager.cpp'
    source = path.read_text()
    source = replace_once(source,
        '  heldMs = millis() - touchDownPoint.timestamp;',
        '''  // BookSync: only time evidenced by contact samples counts as a hold.
  // A cached down state must not age while rendering or another task stalls.
  heldMs = touchUpPoint.timestamp - touchDownPoint.timestamp;''')
    source = replace_once(source,
        '!touchSuppressed && now - touchDownPoint.timestamp >= TOUCH_LONG_PRESS_MS)',
        '!touchSuppressed && touchUpPoint.timestamp - touchDownPoint.timestamp >= TOUCH_LONG_PRESS_MS)')
    # Releases preserve the last confirmed contact time, rather than treating
    # an interval without polling (possibly wholly finger-up) as held time.
    source = source.replace('lastTouchHeldDurationMs = now - touchDownPoint.timestamp;',
                            'lastTouchHeldDurationMs = touchUpPoint.timestamp - touchDownPoint.timestamp;')
    source = replace_once(source,
        '  if (!(status & 0x80)) {  // buffer not ready',
        '''  if (!(status & 0x80)) {  // buffer not ready
    // BookSync: GT911 reports edges/changes, not repeated stationary frames.
    // A successful status read with no queued edge confirms its latched state.
    // Failed reads above must never advance this observation timestamp.
    if (touchPressed) {
      // A status read confirms contact now, not throughout an unpolled gap.
      // Keep the duration conservative if the main task missed its cadence.
      const auto gap = now - touchUpPoint.timestamp;
      if (gap > TOUCH_SAMPLE_DELAY_MS) touchDownPoint.timestamp += gap - TOUCH_SAMPLE_DELAY_MS;
      touchUpPoint.timestamp = now;
    }''')
    source = replace_once(source,
        '      touchUpPoint = touchPoint;\n      const int dx = static_cast<int>(touchUpPoint.x)',
        '''      if (touchPressed) {
        const auto gap = now - touchUpPoint.timestamp;
        if (gap > TOUCH_SAMPLE_DELAY_MS) touchDownPoint.timestamp += gap - TOUCH_SAMPLE_DELAY_MS;
      }
      touchUpPoint = touchPoint;
      const int dx = static_cast<int>(touchUpPoint.x)''')
    if path.read_text() != source:
        path.write_text(source)

    # X4 Pro's portrait width maps to the native gate axis. A full-width
    # logical dirty box still scans every gate. Reuse the driver's existing
    # B/W snapshot to send only changed bytes, with no additional allocation.
    path = root / 'display/FreeInkDisplay/src/driver/Uc8279X4Driver.cpp'
    source = replace_once(path.read_text(),
        '  _winActive = true;\n  _winX = x;',
        '''  if (_grayBaseValid && _grayBase) {
    uint16_t left = x + w, right = x, top = y + h, bottom = y;
    for (uint16_t row = y; row < y + h; ++row) {
      for (uint16_t col = x / 8; col < (x + w) / 8; ++col) {
        const size_t offset = static_cast<size_t>(row) * _wb + col;
        if (fb[offset] == _grayBase[offset]) continue;
        left = std::min<uint16_t>(left, col * 8);
        right = std::max<uint16_t>(right, col * 8 + 8);
        top = std::min(top, row);
        bottom = std::max<uint16_t>(bottom, row + 1);
      }
    }
    if (right <= left || bottom <= top) return;  // unchanged feedback frame
    x = left; y = top; w = right - left; h = bottom - top;
  }
  _winActive = true;
  _winX = x;''')
    if path.read_text() != source:
        path.write_text(source)

    path = root / 'ui/FreeInkUI/include/components/keyboard/keyboard.h'
    source = path.read_text()
    source = replace_once(source,
        '                const uint32_t nowMs) {',
        '                const uint32_t nowMs, const bool clockIsHeldDuration = false) {')
    source = replace_once(source,
        '        held_ = true;\n        startMs_ = nowMs;',
        '''        // BookSync: a sampled duration starts at observed contact, even if
        // the first dispatch is late. Sliding to another key still re-arms.
        startMs_ = held_ || !clockIsHeldDuration ? nowMs : 0;
        held_ = true;''')
    source = replace_once(source, 'struct KeyboardProps {', '''struct KeyboardProps {
  // BookSync incremental paint: skipped keys still publish identical hit targets.
  bool (*paintKey)(int16_t value, Rect rect, void* context) = nullptr;
  void* paintContext = nullptr;''')
    source = replace_once(source,
        '    bp.enabled = key.enabled && key.kind != KeyKind::Disabled;',
        '''    bp.enabled = key.enabled && key.kind != KeyKind::Disabled;
    if (props.paintKey && !props.paintKey(key.value, keyRect, props.paintContext)) {
      if (bp.enabled && bp.action != NO_ACTION) {
        const Rect padded{static_cast<int16_t>(keyRect.x - bp.hitPadding.left),
                          static_cast<int16_t>(keyRect.y - bp.hitPadding.top),
                          static_cast<int16_t>(keyRect.width + bp.hitPadding.left + bp.hitPadding.right),
                          static_cast<int16_t>(keyRect.height + bp.hitPadding.top + bp.hitPadding.bottom)};
        frame.hit(ensureMinTouchRect(padded, bp.minTouchSize, frame.screen()),
                  bp.action, bp.value, bp.inputMask, bp.state);
      }
      return;
    }''')
    if path.read_text() != source:
        path.write_text(source)
