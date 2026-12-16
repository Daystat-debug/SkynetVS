"""Bind a click to the card visible at press time in either Qt surface."""


def bind_card(button, view, signal):
    pressed = None

    def remember():
        nonlocal pressed
        pressed = view.card_id

    def deliver(_checked=False):
        nonlocal pressed
        saved, pressed = pressed, None
        if saved and saved == view.card_id and button.isVisible() and button.isEnabled():
            signal.emit(saved)

    button.pressed.connect(remember)
    button.clicked.connect(deliver)
