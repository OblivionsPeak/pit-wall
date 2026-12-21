"""Builds "OpMo Pit Wall.simhubdash", the overlay for SimHub. Run it after changing the layout below."""
import json
import uuid
import zipfile
from pathlib import Path

NAME = "OpMo Pit Wall"
W, H = 420, 190
TEXT, DIM, TAN, DARK, RED, CLEAR = "#FFE8EBEF", "#FFA3ADB8", "#FFC4A87A", "#FF17130B", "#FFF85149", "#00FFFFFF"
LEFT, CENTER, RIGHT = 0, 1, 2


def bind(target, expression):
    return {target: {"Formula": {"Expression": expression}, "Mode": 2, "TargetPropertyName": target}}


def prop(name, empty="''"):
    return f"isnull([External.OpMoPitWall.{name}],{empty})"


def text(name, x, y, w, h, size, color=TEXT, align=LEFT, value="", weight="Normal", back=CLEAR, bindings=None):
    return {"$type": "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.TextItem, SimHub.Plugins", "IsTextItem": True, "Font": "Segoe UI",
            "FontWeight": weight, "FontSize": float(size), "Text": value, "TextColor": color, "HorizontalAlignment": align, "VerticalAlignment": 1,
            "BackgroundColor": back, "Left": float(x), "Top": float(y), "Width": float(w), "Height": float(h), "Visible": True, "Name": name,
            "Bindings": bindings or {}}


def items():
    now = prop("BoxNow", "false")
    yield text("Status", 12, 6, 280, 28, 17, weight="SemiBold", bindings=bind("Text", f"if({prop('State')}='', 'Press Start in Pit Wall', {prop('StatusText')})"))
    yield text("TimeLeft", 292, 6, 116, 28, 17, DIM, RIGHT, bindings=bind("Text", prop("TimeLeftText")))
    for name, back, color, shown in (("Box", TAN, DARK, f"if({now}, 0, if({prop('BoxText')}='', 0, 1))"), ("BoxNow", RED, "#FFFFFFFF", f"if({now}, 1, 0)")):
        yield text(name, 12, 38, 396, 46, 28, color, CENTER, weight="Bold", back=back, bindings={**bind("Text", prop("BoxText")), **bind("Visible", shown)})
    yield text("Reason", 12, 86, 396, 20, 13, DIM, CENTER, bindings=bind("Text", prop("BoxReasonText")))
    for i, (label, name) in enumerate((("Fuel", "FuelText"), ("Fuel lasts", "LapsOfFuelText"), ("Used vs plan", "FuelVsPlanText"))):
        yield text(f"{name}Label", 12 + i * 132, 108, 132, 18, 12, DIM, CENTER, label)
        yield text(name, 12 + i * 132, 126, 132, 28, 20, align=CENTER, weight="SemiBold", bindings=bind("Text", prop(name, "'-'")))
    yield text("Next", 12, 158, 396, 24, 14, TAN, CENTER, bindings=bind("Text", prop("NextText")))


def main():
    about = {"ScreenCount": 1.0, "InGameScreensIndexs": [0], "IdleScreensIndexs": [0], "MainPreviewIndex": 0, "IsOverlay": True, "Width": float(W), "Height": float(H),
             "OverlaySizeWarning": False, "MetadataVersion": 2.0, "EnableOnDashboardMessaging": True, "PitScreensIndexs": []}
    # Fixed ids, so installing a newer one replaces this one.
    ident = lambda part: str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://oblivionspeak.github.io/pit-wall/simhub/{part}"))
    dash = {"Version": 2, "Id": ident("dash"), "BaseHeight": H, "BaseWidth": W, "BackgroundColor": "#00000000",
            "Screens": [{"Name": "Car", "InGameScreen": True, "IdleScreen": True, "PitScreen": False, "ScreenId": ident("car"),
                         "IsForegroundLayer": False, "IsBackgroundLayer": False, "BackgroundColor": "#E60D1117", "Items": list(items())}],
            "SnapToGrid": True, "HideLabels": True, "GridSize": 10, "Images": [], "Metadata": about, "ShowOnScreenControls": True, "IsOverlay": True,
            "EnableClickThroughOverlay": True, "EnableOnDashboardMessaging": True}
    more = {"Category": None, "Title": NAME, "Description": "The team car, live, from the OpMo Pit Wall app", "Author": "Operation Motorsport", **about}
    target = Path(__file__).with_name(f"{NAME}.simhubdash")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for ending, content in (("", dash), (".metadata", more)):
            z.writestr(zipfile.ZipInfo(f"{NAME}\\{NAME}.djson{ending}", (2026, 1, 1, 0, 0, 0)), json.dumps(content, indent=1))
    print("Built", target)


if __name__ == "__main__":
    main()
