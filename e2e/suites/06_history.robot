*** Settings ***
Documentation    Saved conversation.
Resource         common.resource
Test Setup       Reset Environment
Test Teardown    Stop Bot
Test Tags        scripted

*** Test Cases ***
Conversation Survives A Restart In A Private File
    [Tags]    positive
    Start Bot
    Exchange    my city is Città di Castello 😀    noted
    Stop Bot
    App File Should Be Private    data/history.json
    Start Bot
    Exchange    where?    there
    ${context}=    Context Sent To Qwen
    Should Be Equal    ${context}[0]    my city is Città di Castello 😀

Old Messages Are Forgotten When The Conversation Is Too Long
    [Tags]    positive
    Start Bot    TELEQWEN_HISTORY_TOKENS=300
    FOR    ${number}    IN RANGE    8
        Exchange    question ${number} ${{'x' * 150}}    answer ${number}
    END
    ${history}=    Saved History
    Should Not Contain    ${{' '.join($history)}}    question 0
    Should Be Equal    ${history}[-1]    answer 7
    Should Be True    len($history) >= 2

History File Can Be Moved
    [Tags]    positive
    Start Bot    TELEQWEN_HISTORY=elsewhere/chat.json
    Exchange    hello    hi
    ${content}=    Read App File    elsewhere/chat.json
    Should Contain    ${content}    hello
    App File Should Not Exist    data/history.json

Damaged History Stops The Bot And Is Not Overwritten
    [Tags]    negative
    FOR    ${content}    IN    not json    []    {"chat_id": "me"}    {"messages": [{"role": "user"}]}
        Write App File    data/history.json    ${content}
        Bot Should Refuse To Start    Invalid history file: data/history.json
        ${after}=    Read App File    data/history.json
        Should Be Equal    ${after}    ${content}
    END

Exchange That Is Too Long Does Not Erase The Others
    [Tags]    negative
    Start Bot    TELEQWEN_HISTORY_TOKENS=100
    Exchange    hello    hi
    ${long}=    Evaluate    'x' * 1000
    Exchange    be long    ${long}
    ${history}=    Saved History
    Should Be Equal    ${history}    ${{['hello', 'hi']}}
    Log Should Contain    too long to be saved
