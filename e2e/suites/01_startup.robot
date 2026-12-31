*** Settings ***
Documentation    Starting the bot: token, settings and connection to Telegram.
Resource         common.resource
Test Setup       Reset Environment
Test Teardown    Stop Bot
Test Tags        scripted

*** Test Cases ***
Bot Starts With A Token From The Environment
    [Tags]    positive
    Start Bot
    ${menu}=    Command Menu
    Should Be Equal    ${menu}    ${{['start', 'clear']}}
    Token Should Not Be In The Log

Bot Starts With A Private Token File
    [Tags]    positive
    Write App File    token    123456:e2e-secret-token\n
    Start Bot    TELEQWEN_TOKEN=wrong    TELEQWEN_TOKEN_FILE=token
    Token Should Not Be In The Log

Bot Asks For The Token In A Terminal And Hides It
    [Tags]    positive
    Start Bot    terminal=123456:e2e-secret-token    TELEQWEN_TOKEN=NONE
    Log Should Contain    Telegram bot token (hidden)
    Token Should Not Be In The Log

Rejected Token Stops The Bot
    [Tags]    negative
    Bot Should Refuse To Start    Telegram rejected the token    TELEQWEN_TOKEN=999:wrong-token
    Log Should Not Contain    999:wrong-token

Empty Token Is Refused
    [Tags]    negative
    Bot Should Refuse To Start    must not be empty    TELEQWEN_TOKEN=${SPACE}

Missing Token Without A Terminal Is Refused
    [Tags]    negative
    Bot Should Refuse To Start    interactive terminal    TELEQWEN_TOKEN=NONE

Token File Readable By Others Is Refused
    [Tags]    negative
    Write App File    token    123456:e2e-secret-token    mode=644
    Bot Should Refuse To Start    chmod 600    TELEQWEN_TOKEN_FILE=token
    Token Should Not Be In The Log

Empty Or Missing Token File Is Refused
    [Tags]    negative
    Bot Should Refuse To Start    No such file    TELEQWEN_TOKEN_FILE=token
    Write App File    token    ${SPACE}
    Bot Should Refuse To Start    token file is empty    TELEQWEN_TOKEN_FILE=token

Invalid Settings Are Refused
    [Tags]    negative
    [Template]    Bot Should Refuse To Start
    OLLAMA_URL must look like                          OLLAMA_URL=localhost:11434
    OLLAMA_NUM_CTX must be a positive integer          OLLAMA_NUM_CTX=many
    TELEQWEN_REQUEST_TIMEOUT must be a positive        TELEQWEN_REQUEST_TIMEOUT=0
    TELEQWEN_ALLOWED_CHAT_ID must be a positive        TELEQWEN_ALLOWED_CHAT_ID=me
    OLLAMA_NUM_CTX must exceed                         OLLAMA_NUM_CTX=8192
