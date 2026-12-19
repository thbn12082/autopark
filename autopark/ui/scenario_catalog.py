"""Tên hiển thị trong tab Đỗ xe. Mã bài và cách dựng sa bàn do lớp ứng dụng quản lý."""
from dataclasses import replace

from autopark.application.scenario_catalog import (
    APP_WIDE_LIMIT_CASES, GROUP_DEMO, GROUP_MANEUVER, GROUP_PARKING, GROUPS,
    MANEUVER_TITLES, MEASURED_VEHICLE, PROJECT, SCENARIOS, Entry, Loaded,
    entries, entry_for_path, load_vehicle_config,
)


# Tên ngắn để đọc ngay khi chọn. Gợi ý giữ lại số đo và cách nhận biết từng biến thể.
_PARKING_MENU = (
    ("Đỗ giữa các xe", (
        ("demo_vuong_goc", "Lùi vào ô vuông góc",
         "Bấm Tìm ô đỗ rồi chọn khoảng trống giữa hai xe. Bấm lại ô để đổi sang tiến vào."),
        ("demo_song_song", "Đỗ song song bên lề",
         "Bấm Tìm ô đỗ rồi chọn khoảng trống dài 51 cm giữa hai xe đỗ dọc lề."),
        ("park_perp_shifted", "Đỗ vuông góc khi xe đứng lệch",
         "Xe xuất phát lệch 8 cm theo chiều dọc, 4 cm theo chiều ngang và xoay 3°. Bấm Tìm ô đỗ để chọn ô."),
        ("park_parallel_shifted", "Đỗ song song khi xe đứng lệch",
         "Xe xuất phát lệch 8 cm theo chiều dọc, 4 cm theo chiều ngang và xoay 3°. Bấm Tìm ô đỗ để chọn ô."),
        ("park_perp_rotated", "Đỗ vuông góc trên sa bàn xoay 90°",
         "Cả sa bàn và xe cùng xoay 90°. Bấm Tìm ô đỗ rồi chọn ô vuông góc."),
        ("park_parallel_rotated", "Đỗ song song trên sa bàn xoay 90°",
         "Cả sa bàn và xe cùng xoay 90°. Bấm Tìm ô đỗ rồi chọn ô dọc lề."),
    )),
    ("Lùi vào và tiến ra khỏi ô hẹp", (
        ("demo_lui_vao_khe", "Lùi vào ô hẹp (cơ bản)",
         "Bài cơ bản. Xe lùi 40 cm giữa hai vách cách nhau 24 cm."),
        ("maneuver_slot_reverse_center", "Lùi thẳng vào ô rộng 24 cm",
         "Xe lùi 40 cm dọc đường giữa ô. So sánh với hai bài xe lệch bên hoặc lệch hướng."),
        ("maneuver_slot_reverse_offset", "Lùi vào ô khi xe lệch trái",
         "Xe lệch 2 cm về bên trái so với đường giữa ô rộng 24 cm."),
        ("maneuver_slot_reverse_yaw", "Lùi vào ô khi đầu xe lệch 4°",
         "Đầu xe chếch 4° so với trục ô rộng 26 cm, cả lúc xuất phát và khi dừng."),
        ("maneuver_slot_forward_exit", "Tiến ra khỏi ô hẹp",
         "Xe tiến 40 cm từ trong ô ra ngoài, giữa hai vách cách nhau 24 cm."),
    )),
    ("Rẽ ở góc vuông", (
        ("demo_cua_hep", "Rẽ trái 90° trong lối hẹp",
         "Đưa xe qua góc chữ L chật. Xe có thể phải tiến và lùi để xoay đủ góc."),
        ("maneuver_turn_left_forward", "Tiến qua góc cua trái",
         "Đầu xe rẽ trái 90° theo lối chữ L."),
        ("maneuver_turn_right_forward", "Tiến qua góc cua phải",
         "Đầu xe rẽ phải 90° theo lối chữ L."),
        ("maneuver_turn_left_reverse", "Lùi qua góc cua trái",
         "Xe bắt đầu ở đầu ra của khúc cua trái và lùi về đầu vào."),
        ("maneuver_turn_right_reverse", "Lùi qua góc cua phải",
         "Xe bắt đầu ở đầu ra của khúc cua phải và lùi về đầu vào."),
        ("maneuver_turn_left_outer_clearance", "Rẽ trái khi phía ngoài rộng hơn",
         "Tường ngoài lùi thêm 2,5 cm để mũi xe có thêm chỗ khi rẽ trái."),
        ("maneuver_turn_right_inner_clearance", "Rẽ phải khi góc trong nhô ra",
         "Tường phía trong khúc cua nhô thêm 1 cm. Quan sát khoảng hở ở đuôi xe."),
    )),
    ("Qua cửa hẹp", (
        ("maneuver_door_forward_center", "Tiến thẳng qua cửa",
         "Xe đi thẳng qua tâm cửa rộng 20 cm."),
        ("maneuver_door_reverse_center", "Lùi thẳng qua cửa",
         "Xe lùi thẳng qua tâm cửa rộng 20 cm."),
        ("maneuver_door_forward_offset_left", "Tiến qua cửa khi xe lệch trái",
         "Xe cách đường giữa cửa 1,5 cm về bên trái. Cửa rộng 20 cm."),
        ("maneuver_door_forward_offset_right", "Tiến qua cửa khi xe lệch phải",
         "Xe cách đường giữa cửa 1,5 cm về bên phải. Cửa rộng 20 cm."),
        ("maneuver_door_forward_yaw", "Tiến chéo qua cửa",
         "Xe lệch phải 1,5 cm, đầu xe chếch trái 3°. Cửa rộng 22 cm."),
    )),
    ("Lượn qua hai cột", (
        ("maneuver_columns_left_s", "Lượn chữ S (trái rồi phải)",
         "Xe đánh lái sang trái trước, rồi sang phải để vượt hai cột so le."),
        ("maneuver_columns_right_s", "Lượn chữ S (phải rồi trái)",
         "Xe đánh lái sang phải trước, rồi sang trái để vượt hai cột so le."),
    )),
    ("Chỉnh hướng và dừng xe", (
        ("maneuver_correction_left_two_cusps", "Chỉnh đầu xe sang trái",
         "Tiến, lùi rồi tiến để chỉnh hướng sang trái giữa hai vách trước và sau."),
        ("maneuver_correction_right_two_cusps", "Chỉnh đầu xe sang phải",
         "Tiến, lùi rồi tiến để chỉnh hướng sang phải giữa hai vách trước và sau."),
        ("maneuver_followup_forward_then_reverse", "Tiến 28 cm rồi dừng",
         "Xe dừng ở đích đầu tiên. Có thể chọn đích mới để thử lùi tiếp."),
    )),
    ("Vị trí không hợp lệ", (
        ("park_invalid_start", "Xuất phát trùng vị trí xe đang đỗ",
         "Vị trí xuất phát nằm ngay trên một xe đã đỗ. Hệ thống phải từ chối lập đường."),
        ("maneuver_refuse_start_overlap", "Xuất phát khi xe chạm vật cản",
         "Thân xe đè lên vật cản ngay từ đầu nên xe phải đứng yên."),
        ("maneuver_refuse_start_body_outside", "Đuôi xe ngoài sa bàn lúc xuất phát",
         "Tâm trục sau nằm trong sa bàn nhưng đuôi xe vượt ra ngoài."),
        ("maneuver_refuse_goal_overlap", "Vật cản nằm ở đích",
         "Thân xe sẽ đè lên vật cản nếu đỗ ở vị trí này."),
        ("maneuver_refuse_goal_tail_overlap", "Góc đuôi xe chạm vật cản khi đỗ",
         "Tâm trục sau không vướng nhưng một góc đuôi xe sẽ chạm vật nhỏ ở đích."),
        ("maneuver_refuse_goal_body_outside", "Mũi xe ngoài sa bàn khi đỗ",
         "Ở đích, tâm trục sau còn trong sa bàn nhưng mũi xe vượt ra ngoài."),
    )),
)


def parking_groups():
    """Chỉ thay chữ và thứ tự trình bày. Giữ nguyên hàm dựng của từng bài."""
    by_key = {entry.key: entry for entry in entries()}
    for group, rows in _PARKING_MENU:
        yield group, [replace(by_key.pop(key), group=group, title=title, note=note)
                      for key, title, note in rows]
    if by_key:
        yield "Tình huống khác", list(by_key.values())
