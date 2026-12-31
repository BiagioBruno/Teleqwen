*** Settings ***
Documentation    Tools for the current time and for persistent notes.
Resource         common.resource
Test Setup       Reset Environment
Test Teardown    Stop Bot
Test Tags        scripted

*** Test Cases ***
Current Time Includes The Weekday And The UTC Offset
    [Tags]    positive    time
    Start Bot
    Use Tool    current_time
    Tool Result Should Match    ^(Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day, 20\\d\\d-\\d\\d-\\d\\dT\\d\\d:\\d\\d:\\d\\d[+]0[12]:00$

Wrong Call Is Explained To Qwen Which Can Correct It
    [Tags]    negative    time
    Start Bot
    Qwen Will Call    current_time    timezone=UTC
    Use Tool    current_time
    Tool Result Should Contain    Tool execution failed    position=0
    Tool Result Should Match    ^\\w+day, 20    position=1

Tool That Does Not Exist Is Refused
    [Tags]    negative    time
    Start Bot
    Use Tool    format_disk
    Tool Result Should Contain    Unknown tool

Note Is Saved, Found After A Restart And Deleted
    [Tags]    positive    notes
    Start Bot
    Use Tool    save_note    text=The boiler filter was replaced in November
    App File Should Be Private    data/notes.json
    Stop Bot
    Start Bot
    Use Tool    search_notes    query=NOVEMBER boiler
    Tool Result Should Contain    The boiler filter was replaced in November
    ${id}=    Note Id    The boiler filter was replaced in November
    Should Match Regexp    ${id}    ^[0-9a-f]{6}$
    Qwen Will Call    delete_note    note_id=${id}    subject=boiler filter
    Qwen Will Answer    ok
    Send Message    delete the note about the boiler filter
    Reply Should Be    ok\n\nDeleted note: The boiler filter was replaced in November
    ${notes}=    Saved Notes
    Should Be Empty    ${notes}

Same Note Is Saved Only Once
    [Tags]    positive    notes
    Start Bot
    Use Tool    save_note    text=milk
    Use Tool    save_note    text=${SPACE}milk${SPACE}
    ${notes}=    Saved Notes
    Should Be Equal    ${notes}    ${{['milk']}}

Long List Shows The Most Recent Notes
    [Tags]    positive    notes
    Save Many Notes    120
    Start Bot
    Use Tool    search_notes    query=${EMPTY}
    Tool Result Should Contain    "older_notes_omitted": 20
    Tool Result Should Contain    "note 119"

Notes File Can Be Moved
    [Tags]    positive    notes
    Start Bot    TELEQWEN_NOTES=elsewhere/notes.json
    Use Tool    save_note    text=milk
    ${content}=    Read App File    elsewhere/notes.json
    Should Contain    ${content}    milk
    App File Should Not Exist    data/notes.json

Search Without Matches Returns Nothing
    [Tags]    negative    notes
    Start Bot
    Use Tool    save_note    text=boiler in November
    Use Tool    search_notes    query=boiler October
    Tool Result Should Contain    {"notes": []}

Invalid Note Requests Change Nothing
    [Tags]    negative    notes
    Start Bot
    Use Tool    save_note    text=keep me
    Use Tool    save_note    text=${SPACE}
    Tool Result Should Contain    must not be empty
    Use Tool    save_note    text=${5}
    Tool Result Should Contain    Invalid type for argument: text
    Use Tool    save_note
    Tool Result Should Contain    missing a required argument
    Use Tool    delete_note    note_id=000000    subject=keep
    Tool Result Should Contain    Note not found
    ${notes}=    Saved Notes
    Should Be Equal    ${notes}    ${{['keep me']}}

Note About Something Else Is Not Deleted
    [Documentation]    If the requested note does not exist, Qwen may choose another one.
    [Tags]    negative    notes
    Start Bot
    Use Tool    save_note    text=The boiler was checked in November
    ${id}=    Note Id    The boiler was checked in November
    Use Tool    delete_note    note_id=${id}    subject=dentist
    Tool Result Should Contain    Nothing was deleted
    ${notes}=    Saved Notes
    Should Be Equal    ${notes}    ${{['The boiler was checked in November']}}

Cut Off Tool Call Is Not Executed
    [Tags]    negative    notes
    Start Bot
    Qwen Will Make Cut Off Call    length    save_note    text=incompl
    Ask    remember this    The model's reply was cut off. Try a shorter request.
    App File Should Not Exist    data/notes.json

Damaged Notes File Is Not Overwritten
    [Tags]    negative    notes
    Write App File    data/notes.json    {"damaged": true}
    Start Bot
    Use Tool    save_note    text=milk
    Tool Result Should Contain    Invalid notes file
    ${content}=    Read App File    data/notes.json
    Should Be Equal    ${content}    {"damaged": true}
