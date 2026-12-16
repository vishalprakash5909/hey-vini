from heyvini import hindi


def test_near_miss_spellings_snap_to_the_closed_list():
    for said, want in [("वाज़ी बढ़ाओ।", "volume up"), ("आवाज बडाओ", "volume up"), ("बढ़ाओ।", "volume up"), ("टीवी बंत करो", "turn off the tv"),
                       ("हलो वी, आवाज़ बंद करो।", "mute"), ("लाइट बढ़ाओ।", "make the lights brighter")]:
        assert hindi.to_command(hindi.strip_wake(said)) == want, said


def test_snapping_never_invents_a_command_from_chatter():
    for t in ["अप्छ़ तुव, नाची रेएज़।", "कुछ और बात", "वो आवाज़ नेटगा।", "आज मौसम कैसा है", "light"]:
        assert hindi.to_command(hindi.strip_wake(t)) is None, t
