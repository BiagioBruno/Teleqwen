*** Settings ***
Documentation    Telegram commands and kinds of message.
Resource         common.resource
Test Setup       Reset Environment
Test Teardown    Stop Bot
Test Tags        scripted

*** Test Cases ***
Start Shows The Instructions
    [Tags]    positive
    Start Bot
    Send Message    /start
    Reply Should Contain    Use /clear to reset the context

Clear Erases The Conversation But Keeps The Notes And The Owner
    [Tags]    positive
    Start Bot
    Exchange    a secret    ok
    Use Tool    save_note    text=keep me
    Send Message    /clear
    Reply Should Contain    Context cleared
    Exchange    what did I say?    nothing
    ${context}=    Context Sent To Qwen
    Should Be Equal    ${context}    ${{['what did I say?']}}
    ${notes}=    Saved Notes
    Should Be Equal    ${notes}    ${{['keep me']}}
    Send Message    hello    chat=2
    Reply Should Contain    another private chat    chat=2

Clear With The Bot Name Works
    [Tags]    positive
    Start Bot
    Exchange    hello    hi
    Send Message    /clear@teleqwen_bot
    Reply Should Contain    Context cleared
    ${history}=    Saved History
    Should Be Empty    ${history}

Unknown Command Shows The Instructions And Is Not Sent To Qwen
    [Tags]    negative
    Start Bot
    Send Message    /delete_everything
    Reply Should Contain    Send me a message
    ${count}=    Request Count
    Should Be Equal As Integers    ${count}    0

Groups, Edited Messages And Photos Are Ignored
    [Tags]    negative
    Start Bot
    Send Group Message    hello
    Send Edited Message    hello
    Send Photo
    There Should Be No Reply
    ${count}=    Request Count
    Should Be Equal As Integers    ${count}    0
    Exchange    hello    hi
