"""Built-in expression names shared by settings, persistence and rotation."""
ANIMALS = {
    'tabby':'狸花猫', 'puppy':'垂耳犬', 'bunny':'长耳兔', 'fox':'赤狐',
    'panda':'熊猫', 'otter':'海獭', 'chick':'小黄啾', 'frog':'树蛙',
}
MOOD_NAMES = {'default':'默认', 'happy':'开心', 'wink':'眨眼', 'love':'爱心',
              'star':'星星眼', 'shy':'害羞', 'pout':'嘟嘴', 'squint':'眯眼', **ANIMALS}
MOOD_IDS = ('random', *MOOD_NAMES)


def mood_choices(random_label='随机变化'):
    return [(random_label,'random'), *((name,key) for key,name in MOOD_NAMES.items())]
