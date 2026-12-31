*** Settings ***
Documentation    Only one person can use the bot.
Resource         common.resource
Test Setup       Reset Environment
Test Teardown    Stop Bot
Test Tags        scripted

*** Test Cases ***
First Chat Becomes The Owner Also After A Restart
    [Tags]    positive
    Start Bot
    Exchange    hello    hi    chat=1
    Stop Bot
    Start Bot
    Exchange    still me    yes    chat=1

Chosen Owner Can Use The Bot
    [Tags]    positive
    Start Bot    TELEQWEN_ALLOWED_CHAT_ID=42
    Exchange    hello    hi    chat=42

Other Chats Are Rejected And Cannot Change Anything
    [Tags]    negative
    Start Bot
    Exchange    private question    private answer    chat=1
    FOR    ${text}    IN    hello    /start    /clear
        Send Message    ${text}    chat=2
        Reply Should Be    This bot is already connected to another private chat.    chat=2
    END
    Stop Bot
    Start Bot
    Send Message    hello    chat=2
    Reply Should Contain    another private chat    chat=2
    ${history}=    Saved History
    Should Be Equal    ${history}    ${{['private question', 'private answer']}}
    ${count}=    Request Count
    Should Be Equal As Integers    ${count}    1

Stranger Cannot Take A Bot With A Chosen Owner
    [Tags]    negative
    Start Bot    TELEQWEN_ALLOWED_CHAT_ID=42
    Send Message    hello    chat=2
    Reply Should Be    This bot is private. Your chat ID is 2.    chat=2
    App File Should Not Exist    data/history.json
    Exchange    hello    hi    chat=42

Chosen Owner Must Match The Saved Conversation
    [Tags]    negative
    Start Bot
    Exchange    hello    hi    chat=1
    Bot Should Refuse To Start    belongs to a different chat    TELEQWEN_ALLOWED_CHAT_ID=42
