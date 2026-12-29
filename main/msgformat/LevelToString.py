def level_str(level: dict):
    s = ""
    if level['artist']: s += f"{level['artist']} - "
    s += level['song']
    if level['creator']: s += f" (by {level['creator']})"
    if 'exp' in level: s += f" ({level['exp']} EXP)"  # 챌린지 레벨에는 경험치가 없다
    return s