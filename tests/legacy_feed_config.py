"""Explicit historical scopes for regression tests of preserved, now-paused formats."""
def legacy(data):
    from facebook_feed.match_packages import schedule
    data['editorial'].update(prediction_images_only=False,max_posts_per_day=10,match_posts_per_day=9)
    data['editorial']['schedule_sast']=dict(schedule(data))
    return data
